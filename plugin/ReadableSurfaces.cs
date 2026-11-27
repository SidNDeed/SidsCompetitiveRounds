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
