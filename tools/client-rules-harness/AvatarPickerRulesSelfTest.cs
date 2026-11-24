using System;
using System.Globalization;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>Ask 5: the avatar-preset picker's rules executed by the client
    /// harness as suite "avatarpicker". Every case prints its measurement in
    /// got=, so a wrong ring, a live button on a dead slot, a wrong action or a
    /// wrong rect is red by its value, not only by PASS/FAIL.</summary>
    internal static partial class AvatarPickerRules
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

            // 1. Labels: players count presets from one.
            var labels = new StringBuilder();
            for (int s = 0; s < Tiles; s++)
            {
                var t = Tile(s, true, true, true, -1, -1);
                if (s > 0) labels.Append(',');
                labels.Append(t.Label);
            }
            Check(r, "tile: the eight labels count presets from one", labels.ToString() == "1,2,3,4,5,6,7,8", labels.ToString());

            // 2. Empty: absent or never authored.
            var absent = Tile(2, false, false, false, -1, -1);
            var unauthored = Tile(3, true, false, true, -1, -1);
            Check(r, "tile: an absent or never-authored slot is empty, wears no ring and has no live button",
                absent.Empty && unauthored.Empty
                && absent.Ring == PickerRing.None && unauthored.Ring == PickerRing.None
                && !absent.ModdedEnabled && !absent.VanillaEnabled && !unauthored.ModdedEnabled && !unauthored.VanillaEnabled,
                "absent empty=" + absent.Empty + " ring=" + absent.Ring + " buttons=" + absent.ModdedEnabled + "/" + absent.VanillaEnabled
                + "; unauthored empty=" + unauthored.Empty + " ring=" + unauthored.Ring + " buttons=" + unauthored.ModdedEnabled + "/" + unauthored.VanillaEnabled);

            // 3. Rings follow the two choices.
            var gold = Tile(0, true, true, true, 0, 5);
            var blue = Tile(5, true, true, true, 0, 5);
            var none = Tile(1, true, true, true, 0, 5);
            Check(r, "tile: the modded choice wears the gold ring, the vanilla choice the blue, the others none",
                gold.Ring == PickerRing.Gold && gold.IsModded && !gold.IsVanilla
                && blue.Ring == PickerRing.Blue && blue.IsVanilla && !blue.IsModded
                && none.Ring == PickerRing.None,
                "slot1=" + gold.Ring + " slot6=" + blue.Ring + " slot2=" + none.Ring);

            // 4. One slot, both choices.
            var both = Tile(4, true, true, true, 4, 4);
            Check(r, "tile: a slot that is both choices wears both rings",
                both.Ring == PickerRing.Both && both.IsModded && both.IsVanilla, "ring=" + both.Ring);

            // 5. A dirty slot: red ring, dead vanilla button, live modded button.
            var dirty = Tile(6, true, true, false, -1, -1);
            Check(r, "tile: a slot with items an unmodded player cannot see wears the red ring, its vanilla button dead and its modded button live",
                dirty.Dirty && !dirty.Empty && dirty.Ring == PickerRing.Red && !dirty.VanillaEnabled && dirty.ModdedEnabled,
                "dirty=" + dirty.Dirty + " ring=" + dirty.Ring + " vanilla=" + dirty.VanillaEnabled + " modded=" + dirty.ModdedEnabled);

            // 6. A dirty slot that is the modded choice: the choice ring wins, the vanilla button stays dead.
            var dirtyGold = Tile(6, true, true, false, 6, -1);
            Check(r, "tile: a dirty slot that is the modded choice keeps the gold ring over the red",
                dirtyGold.Ring == PickerRing.Gold && dirtyGold.Dirty && !dirtyGold.VanillaEnabled,
                "ring=" + dirtyGold.Ring + " vanilla=" + dirtyGold.VanillaEnabled);

            // 7. The Modded button.
            var fresh = Tile(1, true, true, true, 0, -1);
            var current = Tile(0, true, true, true, 0, -1);
            var emptyTile = Tile(7, true, false, true, 0, -1);
            var a1 = ModdedClick(fresh);
            var a2 = ModdedClick(current);
            var a3 = ModdedClick(emptyTile);
            Check(r, "click: modded on a fresh slot sets it, on the current choice clears it, on an empty slot is refused",
                a1 == PickerAction.SetModded && a2 == PickerAction.ClearModded && a3 == PickerAction.Refused,
                "fresh=" + a1 + " current=" + a2 + " empty=" + a3);

            // 8. The Vanilla button.
            var cleanFresh = Tile(2, true, true, true, -1, 5);
            var cleanCurrent = Tile(5, true, true, true, -1, 5);
            var dirtyTile = Tile(6, true, true, false, -1, 5);
            var b1 = VanillaClick(cleanFresh);
            var b2 = VanillaClick(cleanCurrent);
            var b3 = VanillaClick(dirtyTile);
            var b4 = VanillaClick(emptyTile);
            Check(r, "click: vanilla on a clean slot sets it, on the current choice clears it, on a dirty or empty slot is refused",
                b1 == PickerAction.SetVanilla && b2 == PickerAction.ClearVanilla && b3 == PickerAction.Refused && b4 == PickerAction.Refused,
                "clean=" + b1 + " current=" + b2 + " dirty=" + b3 + " empty=" + b4);

            // 9. Calibration.
            float k1 = Calibration(2.5f, 250f, 180f, 75f);
            float k2 = Calibration(0f, 250f, 180f, 75f);
            float k3 = Calibration(2.5f, 0f, 180f, 75f);
            float fb = FallbackK(180f);
            Check(r, "layout: calibration follows a live portrait's scale and background width, else the fallback",
                Near(k1, 1.8f) && Near(k2, 75f) && Near(k3, 75f) && Near(fb, 75f),
                "k=" + F(k1) + " noScale=" + F(k2) + " noBg=" + F(k3) + " fallback(180)=" + F(fb));

            // 10. A part's rect: vanilla's SpawnItem math with a centred pivot.
            float w, h, x, y;
            PartRect(1.2f, 0.8f, 0.5f, 0.5f, 0.5f, 0.1f, 0.2f, 0.3f, -0.1f, 100f, out w, out h, out x, out y);
            Check(r, "layout: a part's rect is vanilla's SpawnItem math, the face offset added to the item offset and everything scaled by k",
                Near(w, 60f) && Near(h, 40f) && Near(x, 40f) && Near(y, 10f),
                "w=" + F(w) + " h=" + F(h) + " x=" + F(x) + " y=" + F(y));

            // 11. A sprite pivoted at its bottom centre is lifted by half its height.
            float w2, h2, x2, y2;
            PartRect(1.0f, 1.0f, 0.5f, 0f, 1f, 0f, 0f, 0f, 0f, 100f, out w2, out h2, out x2, out y2);
            Check(r, "layout: a bottom-pivoted sprite is shifted so its pivot, not its centre, sits on the part's point",
                Near(w2, 100f) && Near(h2, 100f) && Near(x2, 0f) && Near(y2, 50f),
                "w=" + F(w2) + " h=" + F(h2) + " x=" + F(x2) + " y=" + F(y2));

            // 11b. A sprite pivoted at its left edge is shifted right by half its width.
            float w3, h3, x3, y3;
            PartRect(1.0f, 1.0f, 0f, 0.5f, 1f, 0f, 0f, 0f, 0f, 100f, out w3, out h3, out x3, out y3);
            Check(r, "layout: a left-pivoted sprite is shifted so its pivot, not its centre, sits on the part's point",
                Near(w3, 100f) && Near(h3, 100f) && Near(x3, 50f) && Near(y3, 0f),
                "w=" + F(w3) + " h=" + F(h3) + " x=" + F(x3) + " y=" + F(y3));

            // 12b. The write gate (H1).
            bool g1 = WriteAllowed(false, false, -1);
            bool g2 = WriteAllowed(true, false, -1);
            bool g3 = WriteAllowed(false, true, -1);
            bool g4 = WriteAllowed(false, false, 3);
            Check(r, "gate: a nomination runs only in a confirmed menu state with no restoration owed; a room, an unreadable room state or a held home face refuses",
                g1 && !g2 && !g3 && !g4,
                "menu=" + g1 + " room=" + g2 + " unreadable=" + g3 + " heldHome=" + g4);

            // 12. The grid.
            var grid = new StringBuilder();
            for (int s = 0; s < Tiles; s++)
            {
                if (s > 0) grid.Append(' ');
                grid.Append(Row(s)).Append(':').Append(Column(s));
            }
            Check(r, "layout: eight tiles fill four columns and two rows in slot order",
                grid.ToString() == "0:0 0:1 0:2 0:3 1:0 1:1 1:2 1:3", grid.ToString());

            MenuCases(r);
            ListCases(r);
            LeverCase(r);
            return r;
        }

        // ---- fold fix 1 (F1): the QUIT row ------------------------------------------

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

        /// <summary>Every order of the rows: the names the rule picked, each once,
        /// with how many orders there were.</summary>
        private static string Picks(params MenuRow[] rows)
        {
            var seen = new System.Collections.Generic.SortedSet<string>(StringComparer.Ordinal);
            int orders = 0;
            Permute(rows, 0, order =>
            {
                orders++;
                int at = QuitRow(order);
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
            // 13. The frame of the fault: the mod's row (the anchor) and an avatar row still carry QuitButton.
            string a = Picks(M("Local", false, null), M(ModRowName, true, null, anchor: true),
                             M(AvatarRowName, true, null), M("Quit", true, null));
            Check(r, "menu: the template is QUIT in every order of the rows while the mod's own rows carry QuitButton too",
                a == "Quit in 24 orders", a);

            // 14. The anchor by identity alone: its name is none of the mod's.
            string b1 = Picks(M("SomeAnchor", true, "QUIT", anchor: true), M("Quit", true, null));
            string b2 = Picks(M("SomeAnchor", true, "QUIT", anchor: true), M("Local", false, "LOCAL"));
            Check(r, "menu: the anchor is never the template, whatever its name, in both orders",
                b1 == "Quit in 2 orders" && b2 == "(none) in 2 orders", "with QUIT: " + b1 + "; without: " + b2);

            // 15. The two names alone (MainMenuInjector has no anchor).
            string c1 = Picks(M(ModRowName, true, "QUIT"), M("Quit", true, null));
            string c2 = Picks(M(AvatarRowName, true, "QUIT"), M("Quit", true, null));
            Check(r, "menu: a row by one of the mod's two names is never the QUIT row, each in both orders, without any anchor",
                c1 == "Quit in 2 orders" && c2 == "Quit in 2 orders", "mod row: " + c1 + "; avatar row: " + c2);

            // 16. No QUIT, no template.
            string d = Picks(M("Local", false, "LOCAL"), M(ModRowName, true, "QUIT", anchor: true),
                             M(AvatarRowName, true, "QUIT"), M("Options", false, "OPTIONS"));
            Check(r, "menu: without QUIT there is no template, the mod's rows carrying QuitButton and the text QUIT",
                d == "(none) in 24 orders" && QuitRow(null) == -1 && QuitRow(new MenuRow[0]) == -1,
                d + "; null=" + QuitRow(null) + " empty=" + QuitRow(new MenuRow[0]));

            // 17. The text only where no component decided, trimmed and in any case, and never for the mod's rows.
            string e1 = Picks(M("Beenden", true, "BEENDEN"), M("Odd", false, "QUIT"));
            string e2 = Picks(M(ModRowName, false, "QUIT", anchor: true), M(AvatarRowName, true, "QUIT"), M("Exit", false, " Quit "));
            Check(r, "menu: the component decides before the text, and the text fallback never takes a row of the mod's",
                e1 == "Beenden in 2 orders" && e2 == "Exit in 6 orders", "component: " + e1 + "; text: " + e2);

            // 18. Another container's QUIT (the pause menu has one of its own).
            string f1 = Picks(M("PauseQuit", true, "QUIT", sameParent: false), M("Quit", true, null));
            string f2 = Picks(M("PauseQuit", true, "QUIT", sameParent: false), M("Local", false, "LOCAL"));
            Check(r, "menu: a QUIT row of another container is not the template",
                f1 == "Quit in 2 orders" && f2 == "(none) in 2 orders", "with QUIT: " + f1 + "; without: " + f2);
        }

        // ---- fold fix 1 (F2): the list and the logo -----------------------------------

        /// <summary>Where a centred VerticalLayoutGroup puts its first row's upper edge,
        /// from the container's (HorizontalOrVerticalLayoutGroup.SetChildrenAlongAxis and
        /// LayoutGroup.GetStartOffset): nothing left over starts at the padding.</summary>
        private static float FirstRow(float height, int rows, float pitch, int top)
        {
            float surplus = height - (rows * pitch + top);
            return surplus > 0f ? top + surplus * 0.5f : top;
        }

        private static void ListCases(SelfTestResult r)
        {
            // 19. The pitch from the rows' positions.
            float p1 = RowPitch(new[] { -196.5f, -288.5f, -380.5f, -472.5f });
            float p2 = RowPitch(new[] { -196.5f, -288.5f, -380.5f, -472.5f, -472.5f });      // the mod's row, cloned this frame, stands on QUIT
            float p3 = RowPitch(new[] { -150.5f, -242.5f, -334.5f, -426.5f, -610.5f });      // the avatar row left out: one gap of two pitches
            float p4 = RowPitch(new[] { -100f });
            float p5 = RowPitch(new float[0]);
            float p6 = RowPitch(new[] { -10f, -10f, -10f });
            float p7 = RowPitch(null);
            float p8 = RowPitch(new[] { -196.5f, -288.5f, -288.5f });      // two rows and a clone on the second
            Check(r, "list: the pitch is the rows' own distance; a clone the layout has not placed yet and a left-out row do not change it; nothing measured is 0",
                Near(p1, 92f) && Near(p2, 92f) && Near(p3, 92f) && Near(p4, 0f) && Near(p5, 0f) && Near(p6, 0f) && Near(p7, 0f) && Near(p8, 92f),
                "four=" + F(p1) + " cloned=" + F(p2) + " gap=" + F(p3) + " one=" + F(p4) + " none=" + F(p5) + " same=" + F(p6) + " null=" + F(p7) + " two and a clone=" + F(p8));

            // 20. Five rows need nothing; six with the padding stand where five did.
            int s5 = PaddingStep(false, 92f, true, 0);
            int s6 = PaddingStep(true, 92f, true, 0);
            float y5 = FirstRow(669f, 5, 92f, s5);
            float y6 = FirstRow(669f, 6, 92f, 0);
            float y6p = FirstRow(669f, 6, 92f, s6);
            Check(r, "list: five rows take no padding; six rows with it have their first row where five have it, half a pitch under where six stand without",
                s5 == 0 && s6 == 92 && Near(y5, 104.5f) && Near(y6, 58.5f) && Near(y6p, 104.5f) && Near(y6p - y6, 46f),
                "step5=" + s5 + " step6=" + s6 + " first row: five=" + F(y5) + " six=" + F(y6) + " six padded=" + F(y6p));

            // 21. Once, never twice, undone once, and again for a row placed again.
            int have = 0;
            var log = new StringBuilder();
            foreach (bool stands in new[] { true, true, true, false, false, true, false })
            {
                have += PaddingStep(stands, 92f, true, have);
                log.Append(stands ? " stands:" : " gone:").Append(have);
            }
            Check(r, "list: the padding is added once while the row stands, never twice, taken back whole when the row is gone, and added again for a row placed again",
                log.ToString() == " stands:92 stands:92 stands:92 gone:0 gone:0 stands:92 gone:0", log.ToString().Trim());

            // 22. What was added is what is taken back, whatever the pitch reads by then.
            int back = PaddingStep(false, 0f, true, 92);
            int again = PaddingStep(true, 120f, true, 92);
            int fresh = PaddingStep(true, 61.333f, true, 0);
            Check(r, "list: what is taken back is what was added, whatever the pitch reads by then; another container starts from its own",
                back == -92 && again == 0 && fresh == 61, "back=" + back + " again=" + again + " other container=" + fresh);

            // 23. Left alone.
            int n1 = PaddingStep(true, 92f, false, 0);
            int n2 = PaddingStep(true, 0f, true, 0);
            int n3 = PaddingStep(true, -92f, true, 0);
            int n4 = PaddingStep(true, float.NaN, true, 0);
            Check(r, "list: a list that is not centred, and a pitch that was not measured, are left alone",
                n1 == 0 && n2 == 0 && n3 == 0 && n4 == 0, "notCentred=" + n1 + " zero=" + n2 + " negative=" + n3 + " nan=" + n4);
        }

        // ---- fold fix 1 (F4): the lever's grammar ---------------------------------------

        private static void LeverCase(SelfTestResult r)
        {
            var got = new StringBuilder();
            foreach (string want in new[] { "Back:1", "SPortal", "menu:AvatarPresetsButton:7", "menu: Quit ", "Menu:X:1", "menu:", "menus:1", "", null })
            {
                string name;
                bool menu = PressesMenuRow(want, out name);
                got.Append(menu ? " row[" : " button[").Append(name).Append(']');
            }
            Check(r, "lever: menu: names a main-menu row, everything else a button as before, the nonce dropped",
                got.ToString() == " button[Back] button[SPortal] row[AvatarPresetsButton] row[Quit] button[Menu] row[] button[menus] button[] button[]",
                got.ToString().Trim());
        }

        private static bool Near(float a, float b)
        {
            return Math.Abs(a - b) < 0.0005f;
        }

        private static string F(float v)
        {
            return v.ToString("0.###", CultureInfo.InvariantCulture);
        }

        private static void Check(SelfTestResult r, string name, bool ok, string got)
        {
            if (ok) r.Passed++; else r.Failed++;
            r.Report.Append(ok ? "PASS" : "FAIL").Append(" | case=").Append(name)
                    .Append(" | got=").Append(got ?? "(null)").Append('\n');
        }
    }
}
