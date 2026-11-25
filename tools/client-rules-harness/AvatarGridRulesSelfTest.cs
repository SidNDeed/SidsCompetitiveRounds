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
            PlateCases(r);
            MenuCases(r);
            LeverCases(r);
            return r;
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

        // ---- the plate -----------------------------------------------------------------

        private static void PlateCases(SelfTestResult r)
        {
            double c = AvatarGridRules.DigitContrast();
            Check(r, "plate: the digit reads at 4.5 to 1 or more against its opaque plate",
                c >= ReadableColorRules.Minimum, c.ToString("0.00", CultureInfo.InvariantCulture));

            var got = new StringBuilder();
            bool ok = true;
            foreach (float h in new[] { 60f, 100f, 150f, 200f, 300f })
            {
                float side, font, inset;
                AvatarGridRules.Plate(h, out side, out font, out inset);
                bool off = AvatarGridRules.PlateOffMiddle(h, h, side, inset);
                ok &= off && font > 0f && font < side && Near(side, h * AvatarGridRules.PlateShare);
                got.Append(' ').Append(F(h)).Append(':').Append(F(side)).Append('/').Append(F(font)).Append(off ? "" : "!");
            }
            Check(r, "plate: the plate keeps its share of the tile at every size, its digit inside it, off the tile's middle",
                ok, got.ToString().Trim());

            float fs, ff, fi;
            AvatarGridRules.Plate(0f, out fs, out ff, out fi);
            Check(r, "plate: a tile that cannot be measured gets the fallback side; a plate over the middle is refused",
                Near(fs, AvatarGridRules.FallbackPlate) && ff > 0f
                && !AvatarGridRules.PlateOffMiddle(100f, 100f, 50f, 4f) && !AvatarGridRules.PlateOffMiddle(0f, 100f, 10f, 1f),
                "fallback=" + F(fs) + " over the middle=" + AvatarGridRules.PlateOffMiddle(100f, 100f, 50f, 4f));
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

            var page = new StringBuilder();
            foreach (string want in new[] { "avatar:page", "avatar:page:3", "avatar:pages", "avatar:samples:1", "menu:avatar:page", "", null })
                page.Append(MainMenuRowRules.OpensPresetPage(want) ? " page" : " -");
            Check(r, "lever: avatar:page with or without a nonce opens the game's preset page; nothing else does",
                page.ToString() == " page page - - - - -", page.ToString().Trim());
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
