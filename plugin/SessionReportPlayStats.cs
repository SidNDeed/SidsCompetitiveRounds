using System;
using System.Collections.Generic;
using System.Globalization;

namespace CompetitiveRounds
{
    /// <summary>SESSION-STATS-1 - the Unity-free half of the Session report's
    /// "Your play" page: the wire shape of the players' play stats (the
    /// `pstats` list the route adds to each game when the client asks with
    /// `stats=1`), its parser, and the pure maths the page draws from (the
    /// block timing bar's places, the middles, the merge over the shown games).
    ///
    /// FORM B (RULING-7): each game carries one part per participant, the
    /// asker's own first, each named by `of` (the player's id in the body's
    /// `players`). Each part holds THAT player's numbers, measured by that
    /// player's own game: never a verdict, a rule word or a rule's parameter.
    /// The page keeps the parts apart by `of`; nothing here asks "who is me".
    ///
    /// Parsed with the report's own string-aware Members / Elements; every list
    /// is a flat array of integers (no nested arrays) and every list is capped
    /// here at the record limit it comes from, so a body can never make the
    /// page draw more than the records can hold. No catalogue string lives
    /// here (the model translates at its own call sites, #464); the harness
    /// executes this file (tools/client-rules-harness).</summary>
    internal static partial class SessionReportRules
    {
        // -- the part's wire words ------------------------------------------------

        /// <summary>A game with a bar (its record was read; `cut` says whether a
        /// list of it was cut by the record's limits).</summary>
        internal const string PS_OK = "ok";
        /// <summary>The game's mode records no combat evidence (only ranked 1v1 does).</summary>
        internal const string PS_MODE = "mode";
        /// <summary>A ranked 1v1 game with no record of the viewer's own game.</summary>
        internal const string PS_NONE = "none";
        /// <summary>The record's lists are past their retention: no longer kept.</summary>
        internal const string PS_GONE = "gone";
        /// <summary>The game is in the report but its part did not fit under the
        /// body's bound (RULING-1 T10: asking never costs a game).</summary>
        internal const string PS_OMIT = "omit";

        /// <summary>Record limits (backend/api/combat_measures.py COMBAT_WIRE):
        /// contact rows 64 per record (so at most 64 presses meet a shot),
        /// reaction rows 48, shot groups 160, 16 aim-error bins.</summary>
        internal const int PS_OFF_CAP = 64, PS_RX_CAP = 48, PS_CYC_CAP = 160, PS_AIM_BINS = 16;

        /// <summary>The wire form this client reads (`pstats_v`): 2, the list of
        /// one part per participant (FORM B). Another value reads as no part.</summary>
        internal const int PS_WIRE_V = 2;

        /// <summary>At most this many parts are read from one game's list (a
        /// session has two players today; the list form leaves room for more).</summary>
        internal const int PS_PARTS_CAP = 8;

        /// <summary>The bar's axis, ms against the shot reaching the player: 0 is
        /// the contact, negative is a press before it. A press outside is
        /// counted at that end, never drawn at a false place.</summary>
        internal const int BAR_LO_MS = -800, BAR_HI_MS = 400;

        internal sealed class PlayStats
        {
            /// <summary>Whose numbers these are: the player's id in the body.</summary>
            public string Of = "";
            public string State = "";
            /// <summary>A list the bar reads was cut by the record's limits:
            /// "Some presses were not recorded".</summary>
            public bool Cut;
            /// <summary>Shots that reached the viewer in the whole game (the
            /// record's never-trimmed total); null when not stated.</summary>
            public int? Hits;
            /// <summary>Contacts the bar is drawn from, and how many of them met
            /// an active block.</summary>
            public int Drawn, On;
            /// <summary>One entry per press that met a shot: its time against the
            /// contact (ms, negative = before) and whether the block was active
            /// at the contact. Parallel lists.</summary>
            public readonly List<int> Off = new List<int>();
            public readonly List<bool> Act = new List<bool>();
            public bool HasAim;
            public int AimN;
            public readonly long[] AimH = new long[PS_AIM_BINS];
            /// <summary>False when the record's reaction sampler did not run
            /// (not measured): the two reaction tiles say so.</summary>
            public bool HasRx;
            public readonly List<int> RxOn = new List<int>(), RxFirst = new List<int>();
            public bool HasCyc;
            public readonly List<int> CycUnits = new List<int>(), CycMag = new List<int>();
            public bool HasRl;
            public readonly List<int> Rl = new List<int>();

            /// <summary>Whether this game draws a bar: its record was read.</summary>
            public bool HasBar => State == PS_OK;
        }

        /// <summary>One game's `pstats` object, or null when it is not an object.
        /// An unknown state word reads as "none" (no bar, a plain absence line).</summary>
        internal static PlayStats ParsePlayStats(string obj)
        {
            if (string.IsNullOrEmpty(obj) || obj.TrimStart().Length == 0 || obj.TrimStart()[0] != '{') return null;
            var p = new PlayStats();
            string off = null, act = null;
            foreach (var kv in Members(obj))
            {
                switch (kv.Key)
                {
                    case "of": p.Of = Str(kv.Value); break;
                    case "state": p.State = Str(kv.Value); break;
                    case "cut": p.Cut = Num(kv.Value, 0f) != 0f; break;
                    case "hits":
                    {
                        float v = Num(kv.Value, float.NaN);
                        p.Hits = float.IsNaN(v) || v < 0f ? (int?)null : (int)v;
                        break;
                    }
                    case "drawn": p.Drawn = Math.Max(0, (int)Num(kv.Value, 0f)); break;
                    case "on": p.On = Math.Max(0, (int)Num(kv.Value, 0f)); break;
                    case "off": off = kv.Value; break;
                    case "act": act = kv.Value; break;
                    case "aim":
                        foreach (var e in Members(kv.Value))
                        {
                            if (e.Key == "n") p.AimN = Math.Max(0, (int)Num(e.Value, 0f));
                            else if (e.Key == "h")
                            {
                                var bins = Elements(e.Value);
                                for (int i = 0; i < bins.Count && i < PS_AIM_BINS; i++)
                                    p.AimH[i] = Math.Max(0L, (long)Num(bins[i], 0f));
                                p.HasAim = bins.Count > 0;
                            }
                        }
                        break;
                    case "rx":
                        if (kv.Value.TrimStart().StartsWith("{"))
                        {
                            p.HasRx = true;
                            foreach (var e in Members(kv.Value))
                            {
                                if (e.Key == "on") IntList(e.Value, p.RxOn, PS_RX_CAP);
                                else if (e.Key == "first") IntList(e.Value, p.RxFirst, PS_RX_CAP);
                            }
                        }
                        break;
                    case "cyc":
                        if (kv.Value.TrimStart().StartsWith("{"))
                        {
                            p.HasCyc = true;
                            // RULING-17 FIX 2 (D7): two independent lists, each over the
                            // cycles that measured it; a list left out reads as none.
                            foreach (var e in Members(kv.Value))
                            {
                                if (e.Key == "units") IntList(e.Value, p.CycUnits, PS_CYC_CAP);
                                else if (e.Key == "mag") IntList(e.Value, p.CycMag, PS_CYC_CAP);
                            }
                        }
                        break;
                    case "rl":
                        if (kv.Value.TrimStart().StartsWith("["))
                        {
                            p.HasRl = true;
                            IntList(kv.Value, p.Rl, PS_CYC_CAP);
                        }
                        break;
                }
            }
            if (p.State != PS_OK && p.State != PS_MODE && p.State != PS_GONE && p.State != PS_OMIT) p.State = PS_NONE;
            if (p.State == PS_OK && off != null)
            {
                var o = Elements(off);
                var a = act != null ? Elements(act) : new List<string>();
                for (int i = 0; i < o.Count && p.Off.Count < PS_OFF_CAP; i++)
                {
                    float v = Num(o[i], float.NaN);
                    if (float.IsNaN(v)) continue;
                    p.Off.Add((int)v);
                    p.Act.Add(i < a.Count && Num(a[i], 0f) != 0f);
                }
            }
            return p;
        }

        /// <summary>One game's `pstats` list: its part objects in order, at most
        /// PS_PARTS_CAP; a part with no `of` or an `of` already read is skipped
        /// (one part per player). Null when the value is not a list.</summary>
        internal static List<PlayStats> ParsePlayParts(string arr)
        {
            if (string.IsNullOrEmpty(arr) || arr.TrimStart().Length == 0 || arr.TrimStart()[0] != '[') return null;
            var list = new List<PlayStats>();
            var seen = new HashSet<string>();
            foreach (string el in Elements(arr))
            {
                if (list.Count >= PS_PARTS_CAP) break;
                var p = ParsePlayStats(el);
                if (p == null || p.Of.Length == 0 || !seen.Add(p.Of)) continue;
                list.Add(p);
            }
            return list;
        }

        /// <summary>The page's lanes: the players of every game that carries a
        /// part list, whatever became of each player's record (RULING-17 FIX 1).
        /// First every player a part names, in the order the games' lists give
        /// them (the asker's own first, as the server sends); then each such
        /// game's players its `scores` name (the body's player id, the same id
        /// `of` carries) that no part named, in ordinal order. So the player of
        /// a record the server could not read keeps a lane and reads that game
        /// as not recorded.</summary>
        internal static List<string> PlayLanes(IList<Game> games)
        {
            var ids = new List<string>();
            foreach (var g in games)
            {
                if (g == null || g.PStats == null) continue;
                foreach (var p in g.PStats)
                    if (!ids.Contains(p.Of)) ids.Add(p.Of);
            }
            foreach (var g in games)
            {
                if (g == null || g.PStats == null) continue;
                var rest = new List<string>();
                foreach (string id in g.Scores.Keys)
                    if (!string.IsNullOrEmpty(id) && !ids.Contains(id)) rest.Add(id);
                rest.Sort(StringComparer.Ordinal);
                ids.AddRange(rest);
            }
            return ids;
        }

        /// <summary>RULING-17 FIX 1 (c): THE one decision whether the "Your play"
        /// page is built from the parts. The lanes when the body carries the
        /// part's form (FORM B), none otherwise; the F5 model (BuildMine) and the
        /// stream (BroadcastMinePages) both ask it, so the stream shows the page
        /// exactly when F5 builds it.</summary>
        internal static List<string> MineLanes(Envelope env)
        {
            return env != null && env.PStatsV == PS_WIRE_V ? PlayLanes(env.Games) : new List<string>();
        }

        /// <summary>One game's part of player `of`, or null when the game's list
        /// holds none (the page then says the game was not recorded for them).</summary>
        internal static PlayStats PartOf(Game g, string of)
        {
            if (g == null || g.PStats == null) return null;
            foreach (var p in g.PStats)
                if (p.Of == of) return p;
            return null;
        }

        /// <summary>Player `of`'s part of every game, in game order (null where a
        /// game holds none): one lane's input, never another player's part.</summary>
        internal static List<PlayStats> PartsOf(IList<Game> games, string of)
        {
            var list = new List<PlayStats>();
            foreach (var g in games) list.Add(PartOf(g, of));
            return list;
        }

        /// <summary>A flat integer array into `into`, at most `cap` values; a
        /// non-number is skipped.</summary>
        private static void IntList(string arr, List<int> into, int cap)
        {
            foreach (string s in Elements(arr))
            {
                if (into.Count >= cap) return;
                float v = Num(s, float.NaN);
                if (!float.IsNaN(v)) into.Add((int)v);
            }
        }

        // -- the maths the page draws from (pure) -----------------------------------

        /// <summary>The middle of a list: the LOWER middle value of the sorted
        /// list (an observed value, never an average of two); null for none.
        /// The server's per-game `mid` follows the same rule.</summary>
        internal static int? LowerMiddle(IList<int> xs)
        {
            if (xs == null || xs.Count == 0) return null;
            var s = new List<int>(xs);
            s.Sort();
            return s[(s.Count - 1) / 2];
        }

        /// <summary>The bin (0-based) holding the lower-middle sample of a
        /// histogram; -1 when it holds none.</summary>
        internal static int MiddleBin(long[] h)
        {
            if (h == null) return -1;
            long n = 0;
            foreach (long v in h) n += Math.Max(0L, v);
            if (n <= 0) return -1;
            long k = (n - 1) / 2, run = 0;
            for (int i = 0; i < h.Length; i++)
            {
                run += Math.Max(0L, h[i]);
                if (run > k) return i;
            }
            return h.Length - 1;
        }

        /// <summary>One drawn bar: the lines' places (0..1 along the axis), their
        /// form, the presses beyond each end, and the numbers beside it.</summary>
        internal sealed class TimingBar
        {
            public readonly List<float> X = new List<float>();
            public readonly List<bool> Act = new List<bool>();
            public int Left, Right;
            /// <summary>Shots that reached the player: the sum of the games'
            /// stated totals, null when a game of the bar states none.</summary>
            public int? Hits;
            public int Drawn, On, Games;
            public int? Mid;
            public bool Cut;
            /// <summary>The place of 0 (the contact) along the axis.</summary>
            public float Zero => (0f - BAR_LO_MS) / (BAR_HI_MS - BAR_LO_MS);
        }

        /// <summary>The bar over the given games: only games that draw a bar are
        /// read (an absent or past-retention game is never a bar of zero).</summary>
        internal static TimingBar ComposeBar(IList<PlayStats> games)
        {
            var b = new TimingBar();
            var all = new List<int>();
            bool hitsKnown = true;
            int hits = 0;
            foreach (var p in games)
            {
                if (p == null || !p.HasBar) continue;
                b.Games++;
                b.Cut |= p.Cut;
                b.Drawn += p.Drawn;
                b.On += p.On;
                if (p.Hits.HasValue) hits += p.Hits.Value; else hitsKnown = false;
                for (int i = 0; i < p.Off.Count; i++)
                {
                    int v = p.Off[i];
                    all.Add(v);
                    if (v < BAR_LO_MS) { b.Left++; continue; }
                    if (v > BAR_HI_MS) { b.Right++; continue; }
                    b.X.Add((v - BAR_LO_MS) / (float)(BAR_HI_MS - BAR_LO_MS));
                    b.Act.Add(i < p.Act.Count && p.Act[i]);
                }
            }
            b.Hits = b.Games > 0 && hitsKnown ? hits : (int?)null;
            b.Mid = LowerMiddle(all);
            return b;
        }

        /// <summary>The "Your play" pages: the first row of every page when the
        /// first page holds `firstFits` game rows (under the set bar and the
        /// tiles) and every later page `nextFits`. Page 0 always exists; no row is
        /// dropped and every row lands on exactly one page.</summary>
        internal static List<int> MinePageStarts(int rows, int firstFits, int nextFits)
        {
            var starts = new List<int> { 0 };
            int i = Math.Max(0, firstFits), step = Math.Max(1, nextFits);
            while (i < rows)
            {
                starts.Add(i);
                i += step;
            }
            return starts;
        }

        /// <summary>Every value of one list over the games that carry it.</summary>
        internal static List<int> Gather(IList<PlayStats> games, Func<PlayStats, List<int>> pick, Func<PlayStats, bool> has)
        {
            var all = new List<int>();
            foreach (var p in games)
                if (p != null && has(p)) all.AddRange(pick(p));
            return all;
        }

        /// <summary>The summed aim histogram over the games that carry one, and
        /// its sample count (0 when no game carries one).</summary>
        internal static long[] GatherAim(IList<PlayStats> games, out int n)
        {
            var h = new long[PS_AIM_BINS];
            n = 0;
            foreach (var p in games)
            {
                if (p == null || !p.HasAim) continue;
                n += p.AimN;
                for (int i = 0; i < PS_AIM_BINS; i++) h[i] += p.AimH[i];
            }
            return h;
        }

        /// <summary>RULING-17 FIX 5: the sum a side's aim shares are over, the
        /// volleys its histogram holds (every bin; the last bin is open-ended);
        /// 0 for no histogram. The page shows this number beside the picture.</summary>
        internal static long AimTotal(long[] h)
        {
            long n = 0;
            if (h != null) foreach (long v in h) n += Math.Max(0L, v);
            return n;
        }

        /// <summary>RULING-16 F-A: the players' aim pictures on ONE axis. Each
        /// bin's bar is that player's share of their own histogram's total; every
        /// side is drawn against one top, the largest share of any side drawn.
        /// Per side: the fraction of the picture's height of each bin, or null
        /// (nothing drawn) for a side with no histogram or a total of zero.</summary>
        internal static List<float[]> AimFractions(IList<long[]> sides)
        {
            var shares = new List<float[]>();
            float top = 0f;
            foreach (var h in sides)
            {
                long n = AimTotal(h);
                if (h == null || n <= 0) { shares.Add(null); continue; }
                var s = new float[h.Length];
                for (int i = 0; i < h.Length; i++)
                {
                    s[i] = Math.Max(0L, h[i]) / (float)n;
                    if (s[i] > top) top = s[i];
                }
                shares.Add(s);
            }
            for (int k = 0; k < shares.Count; k++)
            {
                if (shares[k] == null) continue;
                for (int i = 0; i < shares[k].Length; i++) shares[k][i] /= top;
            }
            return shares;
        }

        // -- T12 client part (RULING-10, -11, -12): what the stream and the F5 view
        //    draw the same way. Pure; the harness executes each one. -------------

        /// <summary>RULING-11 (ii): an aim error in mrad (the record's unit, which
        /// the model keeps: the edges and the histogram stay mrad) as the page
        /// writes it: degrees with one decimal, invariant digits.</summary>
        internal static string AimDegrees(long mrad)
            => (mrad * 180.0 / (Math.PI * 1000.0)).ToString("F1", CultureInfo.InvariantCulture);

        /// <summary>RULING-12 (a): THE shape of a press mark in a box of height
        /// `h` whose top is `y`, as (top, height) segments: a block active at the
        /// contact is one full line; a block not active is the same line broken
        /// in its middle, so the form reads without its colour (RULING-11 (i)).
        /// The lane's marks and the key's marks are both drawn from this one
        /// function (the view's DrawPressMark), so the key cannot drift from the
        /// lane.</summary>
        internal static List<float[]> PressMarkSegments(float y, float h, bool active)
        {
            float inset = Math.Min(3f, h * 0.1f);
            var segs = new List<float[]>();
            if (active)
            {
                segs.Add(new[] { y + inset, h - 2f * inset });
                return segs;
            }
            float mid = y + h / 2f, gap = h * 0.22f;
            segs.Add(new[] { y + inset, mid - gap - y - inset });
            segs.Add(new[] { mid + gap, y + h - inset - mid - gap });
            return segs;
        }

        /// <summary>RULING-11 (iii): a tile's head laid in rows no wider than
        /// `maxW` as `width` measures them (the view passes its own style's
        /// measure). Greedy by words, which uses the fewest rows any split at the
        /// spaces can; a word wider than a row is split by characters. At most
        /// `maxRows` rows: what does not fit ends the last row with "...", so no
        /// row crosses the tile's edge.</summary>
        internal static List<string> HeadRows(string head, Func<string, float> width, float maxW, int maxRows)
        {
            var rows = new List<string>();
            if (string.IsNullOrEmpty(head) || maxRows < 1) return rows;
            var all = new List<string>();
            string cur = "";
            foreach (string w0 in head.Split(new[] { ' ' }, StringSplitOptions.RemoveEmptyEntries))
            {
                string w = w0;
                string trial = cur.Length == 0 ? w : cur + " " + w;
                if (width(trial) <= maxW) { cur = trial; continue; }
                if (cur.Length > 0) { all.Add(cur); cur = ""; }
                while (w.Length > 1 && width(w) > maxW)
                {
                    int k = w.Length - 1;
                    while (k > 1 && width(w.Substring(0, k)) > maxW) k--;
                    all.Add(w.Substring(0, k));
                    w = w.Substring(k);
                }
                cur = w;
            }
            if (cur.Length > 0) all.Add(cur);
            if (all.Count <= maxRows) return all;
            rows.AddRange(all.GetRange(0, maxRows - 1));
            string last = string.Join(" ", all.GetRange(maxRows - 1, all.Count - maxRows + 1).ToArray());
            while (last.Length > 0 && width(last + "...") > maxW) last = last.Substring(0, last.Length - 1);
            rows.Add(last.TrimEnd() + "...");
            return rows;
        }

        /// <summary>RULING-10 and RULING-11: the "Your play" pages of the
        /// broadcaster's playback. The stream shows the SET page alone (the bar
        /// and the tiles; the per-game rows stay F5's continuation pages), in the
        /// report's own page order (after Progress), whenever the body carries
        /// the part, exactly when the F5 model builds the page from it (both
        /// ask MineLanes, RULING-17 FIX 1); a body without the part adds no
        /// page.</summary>
        internal static int BroadcastMinePages(Envelope env)
            => MineLanes(env).Count > 0 ? 1 : 0;
    }
}
