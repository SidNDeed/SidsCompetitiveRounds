using System;

namespace CompetitiveRounds
{
    /// <summary>UI pass 1 (U4): how much room a name has. A board's player column
    /// takes what its neighbours do not need, a name is cut by measure and only as
    /// far as its title needs the room, the name at the page's top left runs up to
    /// the page's title. Unity-free, executed by the client rules harness (suite
    /// "uipass").</summary>
    internal static class BoardTextRules
    {
        /// <summary>The share of its column a name keeps when its title wants the
        /// room too.</summary>
        internal const float NameShare = 0.6f;

        /// <summary>The columns of one board. A neighbour is as wide as its widest
        /// text asks and never wider than it was built; the player column takes the
        /// rest, so the row stays as wide as it was. A need of 0 is not known: that
        /// column stays as built.</summary>
        internal static float[] Columns(float[] built, float[] need, int player)
        {
            var w = new float[built.Length];
            float freed = 0f;
            for (int i = 0; i < built.Length; i++)
            {
                w[i] = built[i];
                if (i == player || i >= need.Length || !(need[i] > 0f) || need[i] >= built[i]) continue;
                w[i] = (float)Math.Ceiling(need[i]);
                freed += built[i] - w[i];
            }
            w[player] += freed;
            return w;
        }

        /// <summary>How wide a name may be in a column its title shares: all the
        /// title leaves, and never less than NameShare of the column.</summary>
        internal static float NameRoom(float column, float titleWidth)
        {
            return Math.Max(column * NameShare, column - Math.Max(0f, titleWidth));
        }

        /// <summary>UI pass 1 (1B, the look's ROW WITH A BUTTON AT ITS END): the room each name of a line has in
        /// <paramref name="room"/>, what the rest of the line leaves. A name that wants no more than an even share keeps
        /// what it wants; the others share what is left evenly, so every name keeps what it wants when all fit. Nothing
        /// is shared below zero.</summary>
        internal static float[] NameShares(float[] want, float room)
        {
            int n = want == null ? 0 : want.Length, open = n;
            var share = new float[n];
            var done = new bool[n];
            float left = Math.Max(0f, room);
            while (open > 0)
            {
                float even = left / open;
                bool kept = false;
                for (int i = 0; i < n; i++)
                    if (!done[i] && want[i] <= even) { share[i] = Math.Max(0f, want[i]); left -= share[i]; done[i] = true; open--; kept = true; }
                if (kept) continue;
                for (int i = 0; i < n; i++) if (!done[i]) { share[i] = even; done[i] = true; }
                open = 0;
            }
            return share;
        }

        /// <summary>The room from a name's left edge to the beginning of the text
        /// that stands centred further right in the same row.</summary>
        internal static float RoomBefore(float left, float centre, float width, float gap, float least)
        {
            return Math.Max(least, centre - width / 2f - gap - left);
        }

        /// <summary>The height of a box that shows the end of a text and no half line
        /// at its upper edge: the highest line top that fits the built height, or the
        /// built height where none is known.</summary>
        internal static float WholeLines(float built, float[] tops)
        {
            float best = 0f;
            foreach (float top in tops) if (top <= built && top > best) best = top;
            return best > 0f ? best : built;
        }

        /// <summary>Whether a cell's visible text has lost part of what it stands
        /// for: one of the parts is not in it whole.</summary>
        internal static bool Lost(string shown, string name, string title)
        {
            string s = shown ?? "";
            return (!string.IsNullOrEmpty(name) && s.IndexOf(name, StringComparison.Ordinal) < 0)
                || (!string.IsNullOrEmpty(title) && s.IndexOf("[" + title + "]", StringComparison.Ordinal) < 0);
        }
    }
}
