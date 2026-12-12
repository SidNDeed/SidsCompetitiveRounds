using System;

namespace CompetitiveRounds
{
    /// <summary>Bug report 470 (the top three rows): the fixed colours of the 1v1, 2v2 and FFA boards' cells, in ONE
    /// table the boards read. Each cell is either shown as written, because it reads at 4.5 to 1 (Minimum) against the
    /// model of every row background it stands on (the plain row, the three podium rows and the 1v1 board's selected
    /// row, each RowBack of its tint) and against that tint over the 1v1 board's ground; or it passes the rule where it
    /// is drawn (CellOn, ReadableColorRules.Hex against the row's model; for a colour tag inside the cell's text,
    /// the same lift through ReadableColorRules.Spans). No cell is left under 4.5 as written. Unity-free, executed by the client rules harness (suite
    /// "uipass").</summary>
    internal static class ReadableSurfaces
    {
        /// <summary>What the rule does with a cell's colour on a tinted row.</summary>
        internal enum Use { Shown, Lifted }

        /// <summary>One cell colour: its name, the boards that draw it, its channels as the boards paint them (0 to 1)
        /// and its use.</summary>
        internal sealed class Cell
        {
            internal readonly string Name, Boards;
            internal readonly float R, G, B;
            internal readonly Use Use;

            internal Cell(string name, string boards, float r, float g, float b, Use use)
            {
                Name = name; Boards = boards; R = r; G = g; B = b; Use = use;
            }

            /// <summary>A cell written as "#RRGGBB" (a colour tag's colour).</summary>
            internal Cell(string name, string boards, string hex, Use use)
            {
                double r, g, b;
                ReadableColorRules.Parse(hex, out r, out g, out b);
                Name = name; Boards = boards; R = (float)r; G = (float)g; B = (float)b; Use = use;
            }

            /// <summary>The colour as "#RRGGBB".</summary>
            internal string Hex { get { return HexOf(R, G, B); } }
        }

        internal const string AllBoards = "1v1 2v2 FFA";

        internal static readonly Cell Rank1 = new Cell("rank number, rank 1", AllBoards, 1f, 0.84f, 0f, Use.Shown);
        internal static readonly Cell Rank2 = new Cell("rank number, rank 2", AllBoards, 0.75f, 0.75f, 0.75f, Use.Shown);
        internal static readonly Cell Rank3 = new Cell("rank number, rank 3", AllBoards, 0.8f, 0.5f, 0.2f, Use.Lifted);
        internal static readonly Cell RankBelow = new Cell("rank number, below the podium", AllBoards, 1f, 0.85f, 0.3f, Use.Shown);
        internal static readonly Cell Level = new Cell("level", "1v1", 0.4f, 0.8f, 1f, Use.Shown);
        internal static readonly Cell PlayerName = new Cell("name", AllBoards, 1f, 1f, 1f, Use.Shown);
        internal static readonly Cell PlayerNameLocal = new Cell("name, the local player", AllBoards, 0f, 1f, 0f, Use.Shown);
        internal static readonly Cell PlayerNameInactive = new Cell("name, an inactive player (NativeUI.InactiveGrey)", AllBoards, "#8A8A96", Use.Lifted);
        internal static readonly Cell OnlineDot = new Cell("the online dot (NativeUI.OnlineDot)", AllBoards, "#66FF88", Use.Shown);
        internal static readonly Cell TitleGlint = new Cell("a podium title's glint", AllBoards, 1f, 1f, 1f, Use.Shown);
        internal static readonly Cell Rating = new Cell("rating", AllBoards, 1f, 1f, 1f, Use.Shown);
        internal static readonly Cell Deviation = new Cell("rating deviation", "2v2 FFA", "#9AA0A6", Use.Lifted);
        internal static readonly Cell Wins = new Cell("wins", "1v1", 0f, 1f, 0f, Use.Shown);
        internal static readonly Cell Losses = new Cell("losses", "1v1", 1f, 0.4f, 0.4f, Use.Lifted);
        internal static readonly Cell Figures = new Cell("the other figures (ratio, games, wins, places, gold, xp)", AllBoards, 0.7f, 0.7f, 0.75f, Use.Shown);
        internal static readonly Cell Gold = new Cell("gold", "1v1", 1f, 0.85f, 0.3f, Use.Shown);
        internal static readonly Cell GoldHidden = new Cell("the word for hidden gold", "1v1", "#888888", Use.Lifted);

        /// <summary>The table, in one order: every cell colour the three boards draw.</summary>
        internal static readonly Cell[] Cells = {
            Rank1, Rank2, Rank3, RankBelow, Level, PlayerName, PlayerNameLocal, PlayerNameInactive, OnlineDot, TitleGlint,
            Rating, Deviation, Wins, Losses, Figures, Gold, GoldHidden };

        /// <summary>The rank number's cell for <paramref name="rank"/>.</summary>
        internal static Cell RankCell(int rank)
        {
            return rank == 1 ? Rank1 : rank == 2 ? Rank2 : rank == 3 ? Rank3 : RankBelow;
        }

        /// <summary>What a cell shows, as "#RRGGBB", on a row whose texts stand on <paramref name="back"/> (the row's
        /// model, "#RRGGBB"): a Lifted cell through ReadableColorRules.Hex against it, every other cell as written.</summary>
        internal static string CellOn(Cell cell, string back)
        {
            string hex = cell.Hex;
            return cell.Use == Use.Lifted ? ReadableColorRules.Hex(hex, hex, back) : hex;
        }

        // -- bug report 470: the surfaces lighter than the page that a text the rule lifts stands on ---------------

        /// <summary>What lies beneath a surface that lies on the page itself: ReadableColorRules.Background, the
        /// lightest dark the page shows, so a model is never darker than the screen.</summary>
        internal const string Page = "page";
        internal const string MailRow = "mail row";
        internal const string MailUnreadRow = "mail unread row";
        internal const string FfaRecentRow = "FFA recent row";
        internal const string ShopRow = "shop row";
        internal const string ShopSelectedRow = "shop selected row";
        internal const string AchievementEarners = "achievement earners";
        internal const string LadderOpen = "title ladder entry, open";
        internal const string LadderDrop = "title ladder dropdown";
        internal const string LadderDropRow = "title ladder dropdown row";
        internal const string LadderDropHeld = "title ladder dropdown, held tier";

        /// <summary>One surface: its name, its tint as the image is painted (r, g, b and alpha, 0 to 1) and the name of
        /// what it lies on.</summary>
        internal sealed class Surface
        {
            internal readonly string Name, Beneath;
            internal readonly float R, G, B, A;

            internal Surface(string name, float r, float g, float b, float a, string beneath)
            {
                Name = name; R = r; G = g; B = b; A = a; Beneath = beneath;
            }
        }

        /// <summary>The table of surfaces, in one order: the mail list's read and unread rows (MailUI.C_ROW,
        /// C_ROWUNREAD), the FFA tab's recent match row (CreateFfaRecentMatchRow's panel), the shop's row and selected
        /// row (NativeUI.C_PANEL, C_ROWSEL), the achievement earners panel, and the title ladder's open entry (its
        /// rung's colour times 0.35 at alpha 0.95; this row is a white rung, the lightest), then (FIX 1 M5) the title
        /// ladder's dropdown (TitleLaddersUI.C_DROP), its tier row (C_CARD) and its held tier's row (its rung's colour
        /// times 0.45 at alpha 0.95; a white rung, the lightest). The dropdown lies on the page and its two rows on the
        /// dropdown; every other surface lies on the page. The same numbers stand beside the images in the code;
        /// test_ui_pass_client.py refuses the two, row by row, when one number differs.</summary>
        internal static readonly Surface[] Surfaces = {
            new Surface(MailRow, 0.14f, 0.15f, 0.19f, 0.92f, Page),
            new Surface(MailUnreadRow, 0.17f, 0.21f, 0.30f, 0.95f, Page),
            new Surface(FfaRecentRow, 0.13f, 0.14f, 0.18f, 0.88f, Page),
            new Surface(ShopRow, 0.10f, 0.11f, 0.14f, 0.92f, Page),
            new Surface(ShopSelectedRow, 0.20f, 0.32f, 0.47f, 0.95f, Page),
            new Surface(AchievementEarners, 0.10f, 0.12f, 0.17f, 0.95f, Page),
            new Surface(LadderOpen, 0.35f, 0.35f, 0.35f, 0.95f, Page),
            new Surface(LadderDrop, 0.08f, 0.09f, 0.12f, 0.97f, Page),
            new Surface(LadderDropRow, 0.07f, 0.08f, 0.10f, 0.97f, LadderDrop),
            new Surface(LadderDropHeld, 0.45f, 0.45f, 0.45f, 0.95f, LadderDrop) };

        /// <summary>FIX 1 M5: a tint (channels and alpha 0 to 1) laid on the model <paramref name="beneath"/>
        /// ("#RRGGBB") as Model lays a surface on what it lies on, on the lighter side: a button on its row.</summary>
        internal static string On(string beneath, double r, double g, double b, double a)
        {
            string tinted = ReadableColorRules.TintedOn(beneath, r, g, b, a);
            return Lum(tinted) >= Lum(beneath) ? tinted : beneath;
        }

        /// <summary>A surface's model, "#RRGGBB": its tint laid over the model of what it lies on, in linear light
        /// (ReadableColorRules.TintedOn), on the lighter side: where the tinted surface is darker than what it lies on
        /// (the shop's row on the page), the model is that of what it lies on, so a colour that reads on the model
        /// reads on both. The page's model is ReadableColorRules.Background. A name the table does not hold is the
        /// page's.</summary>
        internal static string Model(string name)
        {
            return ModelOf(name, 1.0, 1.0, 1.0);
        }

        /// <summary>Model, with the surface's tint channels multiplied by <paramref name="r"/>, <paramref name="g"/>
        /// and <paramref name="b"/> (each held between 0 and 1): the title ladder's open entry, painted with its rung's
        /// colour times the table's 0.35.</summary>
        internal static string ModelOf(string name, double r, double g, double b)
        {
            if (name == Page) return ReadableColorRules.Background;
            foreach (Surface s in Surfaces)
                if (s.Name == name)
                {
                    string beneath = Model(s.Beneath), tinted = ReadableColorRules.TintedOn(beneath, s.R * Held(r), s.G * Held(g), s.B * Held(b), s.A);
                    return Lum(tinted) >= Lum(beneath) ? tinted : beneath;
                }
            return ReadableColorRules.Background;
        }

        private static double Lum(string hex)
        {
            double r, g, b;
            ReadableColorRules.Parse(hex, out r, out g, out b);
            return ReadableColorRules.Luminance(r, g, b);
        }

        private static double Held(double v) { return Math.Max(0.0, Math.Min(1.0, v)); }

        /// <summary>Channels 0 to 1 as "#RRGGBB", each rounded to the nearest byte (as ReadableColorRules writes).</summary>
        internal static string HexOf(double r, double g, double b)
        {
            return "#" + ByteOf(r) + ByteOf(g) + ByteOf(b);
        }

        private static string ByteOf(double c)
        {
            int v = (int)Math.Floor(Math.Max(0.0, Math.Min(1.0, c)) * 255.0 + 0.5);
            return v.ToString("X2", System.Globalization.CultureInfo.InvariantCulture);
        }
    }
}
