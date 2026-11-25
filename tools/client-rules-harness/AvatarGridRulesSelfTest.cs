using System;
using System.Globalization;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>Ask 5 (Sid's word of 25 Nov): the rules of the numbers on the game's
    /// own preset grid, of the choices under it and of the main menu's rows,
    /// executed by the client harness as suite "avatargrid". Every case prints its
    /// measurement in got=, so a wrong number, a wrong step or a wrong row is red by
    /// its value, not only by PASS/FAIL.</summary>
    internal static class AvatarGridRulesCases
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
            NumberCases(r);
            StepCases(r);
            GateCases(r);
            DigitCases(r);
            BlockCases(r);
            RedCases(r);
            RefusalCases(r);
            MenuCases(r);
            LeverCases(r);
            CloneCases(r);
            return r;
        }

        // ---- a clone of a game row: when it is shown; the mod's row: make or keep ------

        private static void CloneCases(SelfTestResult r)
        {
            // made whole at frame 10, every inherited component gone
            bool later = MainMenuRowRules.MayShowClone(true, 10, 11, 0);
            bool same = MainMenuRowRules.MayShowClone(true, 10, 10, 0);
            bool earlier = MainMenuRowRules.MayShowClone(true, 10, 9, 0);
            Check(r, "clone: a whole clone is shown on a later frame, never in the frame it was made in",
                later && !same && !earlier, "later=" + later + " same=" + same + " earlier=" + earlier);
            bool left1 = MainMenuRowRules.MayShowClone(true, 10, 50, 1);
            bool left2 = MainMenuRowRules.MayShowClone(true, 10, 50, 2);
            Check(r, "clone: while an inherited QuitButton or GoBack reads live the clone is not shown, however late",
                !left1 && !left2, "one left=" + left1 + " two left=" + left2);
            bool broken = MainMenuRowRules.MayShowClone(false, 10, 50, 0);
            bool brokenNow = MainMenuRowRules.MayShowClone(false, 10, 10, 0);
            Check(r, "clone: a clone whose making failed at a step is never shown",
                !broken && !brokenNow, "later=" + broken + " same frame=" + brokenNow);

            var got = new StringBuilder();
            foreach (bool held in new[] { true, false })
                foreach (int standing in new[] { 0, 1, 2 })
                    got.Append(' ').Append(held ? "held" : "none").Append('/').Append(standing).Append('=')
                       .Append(MainMenuRowRules.RowAction(held, standing));
            Check(r, "row: a held row is kept, a standing row of the mod is adopted, and a row is made only when none stands",
                got.ToString() == " held/0=Keep held/1=Keep held/2=Keep none/0=Make none/1=Adopt none/2=Adopt", got.ToString().Trim());
            // the host respawn's Reset drops the held row while it stands: the next tick adopts, a tick after keeps
            var first = MainMenuRowRules.RowAction(false, 1);
            var next = MainMenuRowRules.RowAction(true, 1);
            Check(r, "row: after the host respawn's reset with the row standing, the ticks adopt it and then keep it; none makes a row",
                first == MenuRowAction.Adopt && next == MenuRowAction.Keep, "reset tick=" + first + " next tick=" + next);
        }

        // ---- the numbers ---------------------------------------------------------------

        private static void NumberCases(SelfTestResult r)
        {
            var digits = new StringBuilder();
            var numbers = new StringBuilder();
            for (int s = 0; s < 8; s++)
            {
                if (s > 0) { digits.Append(','); numbers.Append(','); }
                digits.Append(AvatarGridRules.TileDigit(s));
                numbers.Append(AvatarGridRules.PresetNumber(s).ToString(CultureInfo.InvariantCulture));
            }
            Check(r, "number: the eight tiles read 1 to 8, the first slot 1, and the tile's digit is the choice's number",
                digits.ToString() == "1,2,3,4,5,6,7,8" && numbers.ToString() == digits.ToString(),
                "digits=" + digits + " numbers=" + numbers);
            Check(r, "number: no slot (-1) has no number and no digit",
                AvatarGridRules.PresetNumber(-1) == 0 && AvatarGridRules.TileDigit(-1) == "",
                "number=" + AvatarGridRules.PresetNumber(-1) + " digit=[" + AvatarGridRules.TileDigit(-1) + "]");
        }

        // ---- the choices' step ---------------------------------------------------------

        private static string Walk(int start, bool[] allowed, int steps)
        {
            var sb = new StringBuilder();
            int v = start;
            for (int i = 0; i < steps; i++)
            {
                v = AvatarGridRules.NextChoice(v, allowed);
                sb.Append(i == 0 ? "" : " ").Append(v.ToString(CultureInfo.InvariantCulture));
            }
            return sb.ToString();
        }

        private static void StepCases(SelfTestResult r)
        {
            var all = new bool[8];
            for (int i = 0; i < 8; i++) all[i] = true;
            string a = Walk(-1, all, 10);
            Check(r, "step: from none a click steps 1 to 8, then none, then 1 again",
                a == "0 1 2 3 4 5 6 7 -1 0", a);

            var clean = new[] { true, false, true, false, false, true, false, false };
            string v = Walk(-1, clean, 5);
            Check(r, "step: a slot that is not allowed is never offered: from none 1, 3, 6, then none, then 1",
                v == "0 2 5 -1 0", v);

            int stale = AvatarGridRules.NextChoice(3, clean);
            Check(r, "step: a current slot that is no longer allowed steps on from where it stands",
                stale == 5, "from 4 (not allowed): " + stale);

            int none = AvatarGridRules.NextChoice(-1, new bool[8]);
            int nul = AvatarGridRules.NextChoice(2, null);
            int empty = AvatarGridRules.NextChoice(-1, new bool[0]);
            Check(r, "step: with no allowed slot the answer is none",
                none == -1 && nul == -1 && empty == -1, "none=" + none + " null=" + nul + " empty=" + empty);
        }

        // ---- the write gate ------------------------------------------------------------

        private static void GateCases(SelfTestResult r)
        {
            bool g1 = AvatarGridRules.WriteAllowed(false, false, -1);
            bool g2 = AvatarGridRules.WriteAllowed(true, false, -1);
            bool g3 = AvatarGridRules.WriteAllowed(false, true, -1);
            bool g4 = AvatarGridRules.WriteAllowed(false, false, 3);
            Check(r, "gate: a choice is written only in a confirmed menu state with no restoration owed; a room, an unreadable room state or a held home face refuses",
                g1 && !g2 && !g3 && !g4,
                "menu=" + g1 + " room=" + g2 + " unreadable=" + g3 + " heldHome=" + g4);
        }

        // ---- L1: the digit outside its tile -----------------------------------------------

        private static void DigitCases(SelfTestResult r)
        {
            var got = new StringBuilder();
            bool ok = true;
            foreach (float h in new[] { 40f, 60f, 80f, 100f, 150f, 200f, 300f })
            {
                var tile = new AvatarBox(100f, 500f, 100f + h, 500f + h);
                float font = AvatarGridRules.LineFont(h);
                foreach (bool above in new[] { true, false })
                {
                    var d = AvatarGridRules.DigitBox(tile, font, above);
                    bool clear = AvatarGridRules.DigitClear(tile, d) && !AvatarGridRules.Intersects(tile, d);
                    bool side = above ? d.YMin >= tile.YMax + AvatarGridRules.RingOut : d.YMax <= tile.YMin - AvatarGridRules.RingOut;
                    bool centred = Near(d.XMin, tile.XMin) && Near(d.XMax, tile.XMax);
                    ok &= clear && side && centred && d.Height >= font;
                    got.Append(' ').Append(F(h)).Append(above ? "^" : "v").Append(d).Append(clear ? "" : "!");
                }
            }
            Check(r, "digit: above or below, the digit never meets its tile or the ring around it, centred on the tile, at least its font tall, at every tile size",
                ok, got.ToString().Trim());

            var t80 = new AvatarBox(0f, 0f, 80f, 80f);
            var plate = new AvatarBox(3.2f, 52.8f, 27.2f, 76.8f);   // the plate of look 2: 24 square, inset 3.2 from the top-left corner
            var touching = new AvatarBox(0f, 82f, 80f, 100f);        // inside the ring's 4 units
            Check(r, "digit: a digit on the tile (look 2's plate) or inside the ring is refused",
                !AvatarGridRules.DigitClear(t80, plate) && !AvatarGridRules.DigitClear(t80, touching),
                "plate clear=" + AvatarGridRules.DigitClear(t80, plate) + " in the ring clear=" + AvatarGridRules.DigitClear(t80, touching));

            var fonts = new StringBuilder();
            bool fok = true;
            foreach (float h in new[] { 0f, 40f, 80f, 112.5f, 200f, 400f })
            {
                float f = AvatarGridRules.LineFont(h);
                fok &= f >= AvatarGridRules.LineMin && f <= AvatarGridRules.LineMax;
                fonts.Append(' ').Append(F(h)).Append(':').Append(F(f));
            }
            fok &= Near(AvatarGridRules.LineFont(80f), 18f) && Near(AvatarGridRules.LineFont(200f), 32f) && Near(AvatarGridRules.LineFont(0f), AvatarGridRules.LineFallback);
            Check(r, "digit: the digit's font is the choice lines' font, 16 % of the tile, held between 18 and 40",
                fok, fonts.ToString().Trim());
        }

        // ---- L2: the block under the grid ------------------------------------------------

        // The room look 2 showed at 1920 x 1080 (tile 80 units): from the tiles' bottom to the top of QUICK
        // MATCH's bar 113 units (163 of the picture's pixels at 1.4375 per unit), less the ring's 4 and the
        // gap's 6 to the block's top: 103.
        private const float Look2Room = 103f;

        // The room look 4 measured (ADD 3): the mod's own log line at 1920 x 1080, "block 91 of room 92 units ...
        // 1 px per unit ... clear 1 px -> DOES NOT FIT".
        private const float Look4Room = 92f;

        private static void BlockCases(SelfTestResult r)
        {
            float font = AvatarGridRules.LineFont(80f);
            float clear = AvatarGridRules.ClearPixels;
            float h = AvatarGridRules.RowHeightFor(Look2Room, font, clear);
            float block = AvatarGridRules.BlockHeight(h, font);
            Check(r, "block: at look 2's room the three rows and the line end at least 4 px above the first row, the rows between their least and their nominal height",
                AvatarGridRules.BlockFits(Look2Room, font, h, clear) && h >= AvatarGridRules.RowHeightMin(font) && h <= AvatarGridRules.RowHeightNominal(font)
                && block + clear <= Look2Room,
                "rows " + F(h) + " line " + F(AvatarGridRules.FourthHeight(font)) + " block " + F(block) + " + clear " + F(clear) + " of room " + F(Look2Room));

            float nominal = AvatarGridRules.RowHeightNominal(font);
            Check(r, "block: look 2's block (rows at the nominal height) does not fit that room: the overlap seen",
                !AvatarGridRules.BlockFits(Look2Room, font, nominal, clear),
                "block " + F(AvatarGridRules.BlockHeight(nominal, font)) + " + clear " + F(clear) + " of room " + F(Look2Room));

            float wide = AvatarGridRules.RowHeightFor(500f, font, clear);
            float none = AvatarGridRules.RowHeightFor(0f, font, clear);
            float tight = AvatarGridRules.RowHeightFor(40f, font, clear);
            Check(r, "block: a large room or no measured room keeps the nominal rows; a tight room never goes under the least",
                Near(wide, nominal) && Near(none, nominal) && Near(tight, AvatarGridRules.RowHeightMin(font))
                && AvatarGridRules.BlockFits(0f, font, none, clear) && !AvatarGridRules.BlockFits(40f, font, tight, clear),
                "wide " + F(wide) + " none " + F(none) + " tight " + F(tight));

            float least = AvatarGridRules.RowHeightMin(font);
            float exact = AvatarGridRules.BlockHeight(least, font);
            Check(r, "block: the 4 px stay clear: a block that reaches the first row's top, or comes nearer than 4 px, does not fit",
                AvatarGridRules.BlockFits(exact + clear, font, least, clear) && !AvatarGridRules.BlockFits(exact + clear - 1f, font, least, clear)
                && !AvatarGridRules.BlockFits(exact, font, least, clear),
                "block " + F(exact) + " at rooms " + F(exact + clear) + ", " + F(exact + clear - 1f) + ", " + F(exact));

            // Look 4 (ADD 3), the room measured on the game's page at 1920 x 1080: 92 units from the block's top to
            // QUICK MATCH's bar, 1 px per unit, the font at its floor (18), the answer line shown. The same room
            // at 2560 x 1440 under the game's ScaleWithScreenSize scaler: the same units at 4/3 px per unit.
            float f4 = AvatarGridRules.LineMin;
            float c1080 = AvatarGridRules.ClearPixels / 1f, c1440 = AvatarGridRules.ClearPixels / (4f / 3f);
            float h1080 = AvatarGridRules.RowHeightFor(Look4Room, f4, c1080), h1440 = AvatarGridRules.RowHeightFor(Look4Room, f4, c1440);
            float b1080 = AvatarGridRules.BlockHeight(h1080, f4), b1440 = AvatarGridRules.BlockHeight(h1440, f4);
            Check(r, "block: at look 4's room (92 units) the three rows and the answer line FIT, at least 4 px clear at 1920 x 1080 and at 2560 x 1440",
                AvatarGridRules.BlockFits(Look4Room, f4, h1080, c1080) && AvatarGridRules.BlockFits(Look4Room, f4, h1440, c1440)
                && (Look4Room - b1080) * 1f >= AvatarGridRules.ClearPixels && (Look4Room - b1440) * (4f / 3f) >= AvatarGridRules.ClearPixels
                && h1080 >= AvatarGridRules.RowHeightMin(f4) && h1440 >= AvatarGridRules.RowHeightMin(f4),
                "1080: rows " + F(h1080) + " block " + F(b1080) + " clear " + F(Look4Room - b1080) + " px; 1440: rows " + F(h1440)
                + " block " + F(b1440) + " clear " + F((Look4Room - b1440) * (4f / 3f)) + " px");
            float look4Rows = 22f;
            Check(r, "block: look 4's own block (rows 22 units) is 91 of the room's 92 and does not fit: the 1 px seen",
                Near(AvatarGridRules.BlockHeight(look4Rows, f4), 91f) && !AvatarGridRules.BlockFits(Look4Room, f4, look4Rows, c1080),
                "block " + F(AvatarGridRules.BlockHeight(look4Rows, f4)) + " + clear " + F(c1080) + " of room " + F(Look4Room));

            float topAbove = AvatarGridRules.BlockTop(0f, 0f, font, false);
            float topBelow = AvatarGridRules.BlockTop(0f, 0f, font, true);
            Check(r, "block: the block's top stands under the rings, and under the digits by their height when they stand below",
                Near(topAbove, -(AvatarGridRules.RingOut + AvatarGridRules.BlockGap))
                && Near(topAbove - topBelow, AvatarGridRules.DigitGap + AvatarGridRules.DigitHeight(font)),
                "above " + F(topAbove) + " below " + F(topBelow));
        }

        // ---- L3: the red ring: one truth for the tile and the words ------------------------

        private static string Tiles(System.Collections.Generic.List<int> l)
        {
            var sb = new StringBuilder("[");
            for (int i = 0; i < l.Count; i++) sb.Append(i == 0 ? "" : ",").Append(l[i].ToString(CultureInfo.InvariantCulture));
            return sb.Append(']').ToString();
        }

        private static void RedCases(SelfTestResult r)
        {
            var none = new bool[8];                                        // eight never-authored presets
            var some = new[] { true, false, true, true, false, true, true, true };
            string a = Tiles(AvatarGridRules.RedTiles(8, -1, none));
            string b = Tiles(AvatarGridRules.RedTiles(8, 1, some));
            string c = Tiles(AvatarGridRules.RedTiles(8, 2, some));
            string d = Tiles(AvatarGridRules.RedTiles(10, 9, some));
            Check(r, "red: only the chosen vanilla tile that is not usable is red: none chosen on eight empty presets is no red tile, an unusable choice its own tile, a usable one none",
                a == "[]" && b == "[1]" && c == "[]" && d == "[9]",
                "empty seat " + a + " vanilla 2 unusable " + b + " vanilla 3 usable " + c + " vanilla 10 outside the list " + d);

            bool ring = true;
            for (int v = -1; v < 8; v++)
                for (int s = 0; s < 8; s++)
                    ring &= AvatarGridRules.IsRed(s, v, some) == AvatarGridRules.RedTiles(8, v, some).Contains(s);
            Check(r, "red: the line's tiles are exactly the tiles the ring painter paints red, for every choice", ring, ring ? "equal" : "differ");

            var f00 = AvatarGridRules.FourthLine(false, 0);
            var f01 = AvatarGridRules.FourthLine(false, 1);
            var f10 = AvatarGridRules.FourthLine(true, 0);
            var f11 = AvatarGridRules.FourthLine(true, 1);
            Check(r, "red: no red tile and no answer, no line; an answer goes before the red line",
                f00 == AvatarFourthLine.None && f01 == AvatarFourthLine.Red && f10 == AvatarFourthLine.Answer && f11 == AvatarFourthLine.Answer,
                f00 + " " + f01 + " " + f10 + " " + f11);
        }

        // ---- L4: the answer to a press that changes nothing ----------------------------------

        private static void RefusalCases(SelfTestResult r)
        {
            var none = new bool[8];
            var one = new bool[8]; one[4] = true;
            var v1 = AvatarGridRules.Refusal(AvatarChoice.Vanilla, false, false, -1, -1, none);
            var m1 = AvatarGridRules.Refusal(AvatarChoice.Modded, false, false, -1, -1, none);
            var a1 = AvatarGridRules.Refusal(AvatarChoice.Auto, false, false, -1, -1, null);
            var v2 = AvatarGridRules.Refusal(AvatarChoice.Vanilla, false, false, -1, -1, one);
            var v3 = AvatarGridRules.Refusal(AvatarChoice.Vanilla, false, false, -1, 3, none);
            var v4 = AvatarGridRules.Refusal(AvatarChoice.Vanilla, false, false, -1, 4, one);
            Check(r, "refusal: at none with no preset to take, each preset line refuses with its own reason; with one to take, from a stale slot, or stepping on to none, nothing is refused",
                v1 == AvatarRefusal.NoVanillaPreset && m1 == AvatarRefusal.NoModdedPreset && a1 == AvatarRefusal.None
                && v2 == AvatarRefusal.None && v3 == AvatarRefusal.None && v4 == AvatarRefusal.None,
                "vanilla " + v1 + " modded " + m1 + " auto " + a1 + " one allowed " + v2 + " stale " + v3 + " last " + v4);

            var g1 = AvatarGridRules.Refusal(AvatarChoice.Auto, true, false, -1, -1, null);
            var g2 = AvatarGridRules.Refusal(AvatarChoice.Modded, false, true, -1, -1, one);
            var g3 = AvatarGridRules.Refusal(AvatarChoice.Vanilla, false, false, 2, -1, one);
            bool same = true;
            foreach (bool room in new[] { false, true })
                foreach (bool unread in new[] { false, true })
                    foreach (int home in new[] { -1, 2 })
                    {
                        var why = AvatarGridRules.Refusal(AvatarChoice.Auto, room, unread, home, -1, null);
                        same &= (why == AvatarRefusal.None) == AvatarGridRules.WriteAllowed(room, unread, home);
                    }
            Check(r, "refusal: the write gate's refusals carry their reason (room, unreadable, a restoration owed) and agree with WriteAllowed in every state",
                g1 == AvatarRefusal.InRoom && g2 == AvatarRefusal.RoomUnreadable && g3 == AvatarRefusal.RestorationOwed && same,
                "room " + g1 + " unreadable " + g2 + " home " + g3 + " gate agrees " + same);

            Check(r, "refusal: an answer stands for its seconds and no longer",
                AvatarGridRules.AnswerLive(10f, 10f + AvatarGridRules.AnswerSeconds) && !AvatarGridRules.AnswerLive(15f, 15f) && !AvatarGridRules.AnswerLive(20f, -1f)
                && AvatarGridRules.AnswerSeconds > 0f,
                "seconds " + F(AvatarGridRules.AnswerSeconds));
        }

        // ---- the main menu's rows (moved with the QUIT row's rule) ---------------------

        private static MenuRow M(string name, bool quitButton, string text, bool anchor = false, bool sameParent = true)
        {
            var m = new MenuRow();
            m.Name = name;
            m.HasQuitButton = quitButton;
            m.Text = text;
            m.IsAnchor = anchor;
            m.SameParent = sameParent;
            return m;
        }

        private static string Picks(params MenuRow[] rows)
        {
            var seen = new System.Collections.Generic.SortedSet<string>(StringComparer.Ordinal);
            int orders = 0;
            Permute(rows, 0, order =>
            {
                orders++;
                int at = MainMenuRowRules.QuitRow(order);
                seen.Add(at < 0 ? "(none)" : order[at].Name);
            });
            return string.Join("+", seen) + " in " + orders.ToString(CultureInfo.InvariantCulture) + " orders";
        }

        private static void Permute(MenuRow[] rows, int from, Action<MenuRow[]> visit)
        {
            if (from == rows.Length) { visit(rows); return; }
            for (int i = from; i < rows.Length; i++)
            {
                var t = rows[from]; rows[from] = rows[i]; rows[i] = t;
                Permute(rows, from + 1, visit);
                t = rows[from]; rows[from] = rows[i]; rows[i] = t;
            }
        }

        private static void MenuCases(SelfTestResult r)
        {
            string choice = MainMenuRowRules.ChoiceRowPrefix + "Modded";
            string a = Picks(M("Local", false, null), M(MainMenuRowRules.ModRowName, true, null), M(choice, true, null), M("Quit", true, null));
            Check(r, "menu: the template is QUIT in every order of the rows while the mod's own row and a choice row carry QuitButton too",
                a == "Quit in 24 orders", a);

            string b1 = Picks(M("SomeAnchor", true, "QUIT", anchor: true), M("Quit", true, null));
            string b2 = Picks(M("SomeAnchor", true, "QUIT", anchor: true), M("Local", false, "LOCAL"));
            Check(r, "menu: the anchor is never the template, whatever its name, in both orders",
                b1 == "Quit in 2 orders" && b2 == "(none) in 2 orders", "with QUIT: " + b1 + "; without: " + b2);

            string c1 = Picks(M(MainMenuRowRules.ModRowName, true, "QUIT"), M("Quit", true, null));
            string c2 = Picks(M(MainMenuRowRules.ChoiceRowPrefix + "Auto", true, "QUIT"), M("Quit", true, null));
            Check(r, "menu: the mod's row and a choice row are never the QUIT row, each in both orders, without any anchor",
                c1 == "Quit in 2 orders" && c2 == "Quit in 2 orders", "mod row: " + c1 + "; choice row: " + c2);

            string d = Picks(M("Local", false, "LOCAL"), M(MainMenuRowRules.ModRowName, true, "QUIT"),
                             M(choice, true, "QUIT"), M("Options", false, "OPTIONS"));
            Check(r, "menu: without QUIT there is no template, the mod's rows carrying QuitButton and the text QUIT",
                d == "(none) in 24 orders" && MainMenuRowRules.QuitRow(null) == -1 && MainMenuRowRules.QuitRow(new MenuRow[0]) == -1,
                d + "; null=" + MainMenuRowRules.QuitRow(null) + " empty=" + MainMenuRowRules.QuitRow(new MenuRow[0]));

            string e1 = Picks(M("Beenden", true, "BEENDEN"), M("Odd", false, "QUIT"));
            string e2 = Picks(M(MainMenuRowRules.ModRowName, false, "QUIT", anchor: true), M(choice, true, "QUIT"), M("Exit", false, " Quit "));
            Check(r, "menu: the component decides before the text, and the text fallback never takes a row of the mod's",
                e1 == "Beenden in 2 orders" && e2 == "Exit in 6 orders", "component: " + e1 + "; text: " + e2);

            string f1 = Picks(M("PauseQuit", true, "QUIT", sameParent: false), M("Quit", true, null));
            string f2 = Picks(M("PauseQuit", true, "QUIT", sameParent: false), M("Local", false, "LOCAL"));
            Check(r, "menu: a QUIT row of another container is not the template",
                f1 == "Quit in 2 orders" && f2 == "(none) in 2 orders", "with QUIT: " + f1 + "; without: " + f2);
        }

        // ---- the broadcast seat's levers -----------------------------------------------

        private static void LeverCases(SelfTestResult r)
        {
            var got = new StringBuilder();
            foreach (string want in new[] { "Back:1", "SPortal", "menu:Online:7", "menu: Quit ", "Menu:X:1", "menu:", "menus:1", "", null })
            {
                string name;
                bool menu = MainMenuRowRules.PressesMenuRow(want, out name);
                got.Append(menu ? " row[" : " button[").Append(name).Append(']');
            }
            Check(r, "lever: menu: names a main-menu row, everything else a button as before, the nonce dropped",
                got.ToString() == " button[Back] button[SPortal] row[Online] row[Quit] button[Menu] row[] button[menus] button[] button[]",
                got.ToString().Trim());
        }

        private static bool Near(float a, float b) { return Math.Abs(a - b) < 0.0005f; }

        private static string F(float v) { return v.ToString("0.###", CultureInfo.InvariantCulture); }

        private static void Check(SelfTestResult r, string name, bool ok, string got)
        {
            if (ok) r.Passed++; else r.Failed++;
            r.Report.Append(ok ? "PASS" : "FAIL").Append(" | case=").Append(name)
                    .Append(" | got=").Append(got ?? "(null)").Append('\n');
        }
    }
}
