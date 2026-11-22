using System;
using System.Collections.Generic;
using System.Globalization;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>
    /// SESSION-STATS-1: the harness's cases for the "Your play" part of the
    /// session report (plugin/SessionReportPlayStats.cs and the `pstats` keys of
    /// SessionReportRules.Parse). Harness-only, like SessionReportRulesSelfTest.cs:
    /// the shipped DLL carries no fixture. Every body is planted; its shape is the
    /// wire the route adds when the client asks with `stats=1` (DESIGN.md s3 of the
    /// lane). Each case prints its name whatever its verdict.
    /// </summary>
    internal static partial class SessionReportRules
    {
        private const string PS_GAME_OK =
            @"{""match_id"":""g1"",""scores"":{""1"":3,""2"":1},""pstats"":{""state"":""ok"",""cut"":0,""hits"":5,""drawn"":5,""on"":2,""off"":[-150,-90,-1200,30,700],""act"":[1,1,0,0,0],""mid"":-90,""aim"":{""n"":10,""h"":[0,1,2,3,4,0,0,0,0,0,0,0,0,0,0,0]},""rx"":{""on"":[300,200,250],""first"":[500,400]},""cyc"":{""units"":[6,5,4],""mag"":[6,6,6]},""rl"":[1600,1700]}}";
        private const string PS_GAME_CUT =
            @"{""match_id"":""g2"",""scores"":{""1"":2,""2"":3},""pstats"":{""state"":""ok"",""cut"":1,""hits"":70,""drawn"":64,""on"":1,""off"":[-60],""act"":[1],""mid"":-60,""rx"":null,""rl"":null}}";
        private const string PS_GAME_GONE =
            @"{""match_id"":""g3"",""scores"":{""1"":3,""2"":2},""pstats"":{""state"":""gone"",""hits"":12}}";
        private const string PS_GAME_MODE =
            @"{""match_id"":""g4"",""scores"":{""1"":3,""2"":0},""pstats"":{""state"":""mode""}}";

        private static string PsBody(params string[] games)
            => @"{""v"":1,""kind"":""ranked"",""pstats_v"":1,""pstats_of"":""1"",""players"":[{""id"":""1"",""name"":""A""},{""id"":""2"",""name"":""B""}],""games"":["
               + string.Join(",", games) + @"],""truncated"":false,""games_omitted"":0}";

        internal static void PlayStatsCases(SelfTestResult r)
        {
            var e = Parse(PsBody(PS_GAME_OK, PS_GAME_CUT, PS_GAME_GONE, PS_GAME_MODE));
            bool four = e != null && e.Games.Count == 4;
            Check(r, "pstats: the part's version and owner parse", e != null && e.PStatsV == 1 && e.PStatsOf == "1",
                  e == null ? "null" : e.PStatsV + " " + e.PStatsOf);
            var ok = four ? e.Games[0].PStats : null;
            Check(r, "pstats: a game's offsets and forms are parallel and in order", ok != null && ok.HasBar
                  && string.Join(",", ok.Off) == "-150,-90,-1200,30,700" && ok.Act.Count == 5 && ok.Act[0] && ok.Act[1] && !ok.Act[2],
                  ok == null ? "null" : string.Join(",", ok.Off) + " act=" + ok.Act.Count);
            Check(r, "pstats: counts, aim, reaction, cycles and reloads parse", ok != null && ok.Hits == 5 && ok.Drawn == 5
                  && ok.On == 2 && ok.HasAim && ok.AimN == 10 && ok.AimH[4] == 4 && ok.HasRx && ok.RxOn.Count == 3
                  && ok.RxFirst.Count == 2 && ok.HasCyc && ok.CycUnits.Count == 3 && ok.HasRl && ok.Rl.Count == 2,
                  ok == null ? "null" : ok.Hits + "/" + ok.Drawn + "/" + ok.On + " aim=" + ok.AimN);
            var cut = four ? e.Games[1].PStats : null;
            Check(r, "pstats: a cut game keeps its bar and says it was cut; null lists read as not measured",
                  cut != null && cut.HasBar && cut.Cut && cut.Hits == 70 && cut.Drawn == 64 && !cut.HasRx && !cut.HasRl && !cut.HasAim,
                  cut == null ? "null" : cut.Cut + " rx=" + cut.HasRx + " rl=" + cut.HasRl);
            var gone = four ? e.Games[2].PStats : null;
            var mode = four ? e.Games[3].PStats : null;
            Check(r, "pstats: a past-retention game and a mode game draw no bar",
                  gone != null && gone.State == PS_GONE && !gone.HasBar && gone.Hits == 12
                  && mode != null && mode.State == PS_MODE && !mode.HasBar && mode.Hits == null,
                  (gone == null ? "null" : gone.State) + " " + (mode == null ? "null" : mode.State));

            // The set bar: only the two games with a bar; the -1200 and +700 presses are counted at the ends.
            var parts = new List<PlayStats>();
            if (four) foreach (var g in e.Games) parts.Add(g.PStats);
            var bar = ComposeBar(parts);
            Check(r, "bar: the set merges only the games that draw a bar", bar.Games == 2 && bar.Hits == 75 && bar.Drawn == 69
                  && bar.On == 3 && bar.Cut, bar.Games + " hits=" + bar.Hits + " drawn=" + bar.Drawn + " on=" + bar.On);
            Check(r, "bar: a press beyond the axis is counted at its end, never a line inside it", bar.Left == 1 && bar.Right == 1
                  && bar.X.Count == 4 && bar.Act.Count == 4, bar.Left + "/" + bar.Right + " lines=" + bar.X.Count);
            bool placed = bar.X.Count == 4 && Near(bar.X[0], (-150f + 800f) / 1200f) && Near(bar.X[2], (30f + 800f) / 1200f)
                          && Near(bar.Zero, 800f / 1200f);
            Check(r, "bar: the range is fixed at -800 to +400 ms whatever the values (R22)",
                  BAR_LO_MS == -800 && BAR_HI_MS == 400 && Near(ComposeBar(new List<PlayStats> { cut }).Zero, bar.Zero),
                  BAR_LO_MS + ".." + BAR_HI_MS);
            Check(r, "bar: lines sit at their ms on the -800..+400 axis and 0 is the contact", placed,
                  bar.X.Count == 0 ? "none" : bar.X[0].ToString(CultureInfo.InvariantCulture));
            Check(r, "bar: the middle press is the lower middle of all offsets", bar.Mid == -90,
                  bar.Mid.HasValue ? bar.Mid.Value.ToString(CultureInfo.InvariantCulture) : "null");
            var none = ComposeBar(new List<PlayStats> { gone, mode, null });
            Check(r, "bar (control): no game with a bar is no bar, never a bar of zero",
                  none.Games == 0 && none.Hits == null && none.X.Count == 0 && none.Mid == null,
                  none.Games + " hits=" + (none.Hits.HasValue ? none.Hits.Value.ToString() : "null"));

            // R22's mutants for the client's bar (RULING-4 point 2). Two claims, each run
            // on the real ComposeBar (green), on its own mutant (red, for its own reason)
            // and on the other claim's mutant (green: each mutant is red for one reason).
            string gA, gB;
            bool realA = AxisIsFixed(ComposeBar, out gA), realB = NoneDropped(ComposeBar, out gB);
            Check(r, "bar R22 (control): the real bar holds the fixed axis and counts every press beyond it",
                  realA && realB, gA + " | " + gB);
            bool mA = AxisIsFixed(MutantRangeFromData, out gA), mAb = NoneDropped(MutantRangeFromData, out gB);
            Check(r, "bar R22 mutant (a): a range read from the report's data reds the fixed-axis claim",
                  !mA && mAb, (mA ? "STAYED GREEN " : "red as required ") + gA + " | count claim " + (mAb ? "green" : "RED") + " " + gB);
            bool mB = NoneDropped(MutantDropBeyond, out gB), mBa = AxisIsFixed(MutantDropBeyond, out gA);
            Check(r, "bar R22 mutant (b): a value beyond the range dropped without its count reds the count claim",
                  !mB && mBa, (mB ? "STAYED GREEN " : "red as required ") + gB + " | axis claim " + (mBa ? "green" : "RED") + " " + gA);

            // Middles and bins.
            Check(r, "middle: lower middle of an even list, an observed value", LowerMiddle(new List<int> { 4, 1, 3, 2 }) == 2
                  && LowerMiddle(new List<int>()) == null, "" + LowerMiddle(new List<int> { 4, 1, 3, 2 }));
            int aimN;
            var h = GatherAim(parts, out aimN);
            Check(r, "aim: the summed histogram's middle bin", aimN == 10 && MiddleBin(h) == 3 && MiddleBin(new long[16]) == -1,
                  aimN + " bin=" + MiddleBin(h));

            // Bounds: a hostile body cannot make the page draw more than the records hold.
            var big = new StringBuilder(@"{""state"":""ok"",""off"":[");
            for (int i = 0; i < 500; i++) big.Append(i == 0 ? "" : ",").Append(-i);
            big.Append(@"],""act"":[1],""rx"":{""on"":[");
            for (int i = 0; i < 300; i++) big.Append(i == 0 ? "" : ",").Append(i);
            big.Append("]}}");
            var hp = ParsePlayStats(big.ToString());
            Check(r, "bounds: offsets cap at 64 and reaction values at 48", hp != null && hp.Off.Count == PS_OFF_CAP
                  && hp.Act.Count == PS_OFF_CAP && hp.RxOn.Count == PS_RX_CAP && hp.Act[0] && !hp.Act[1],
                  hp == null ? "null" : hp.Off.Count + "/" + hp.RxOn.Count);
            var odd = ParsePlayStats(@"{""state"":""later-word""}");
            Check(r, "pstats: an unknown state reads as no record", odd != null && odd.State == PS_NONE && !odd.HasBar,
                  odd == null ? "null" : odd.State);
            var om = ParsePlayStats(@"{""state"":""omit""}");
            var withOmit = ComposeBar(new List<PlayStats> { ok, om });
            Check(r, "pstats: a part that did not fit reads as omit and adds nothing to the set bar (T10)",
                  om != null && om.State == PS_OMIT && !om.HasBar && om.Hits == null && withOmit.Games == 1 && withOmit.Hits == 5,
                  om == null ? "null" : om.State + " games=" + withOmit.Games);

            // A body without the part (a server before it, or the broadcast request).
            var plain = Parse(@"{""v"":1,""kind"":""ranked"",""players"":[],""games"":[{""match_id"":""g1""}]}");
            Check(r, "pstats (control): a body without the part has version 0 and no game part",
                  plain != null && plain.PStatsV == 0 && plain.PStatsOf == "" && plain.Games.Count == 1 && plain.Games[0].PStats == null,
                  plain == null ? "null" : plain.PStatsV.ToString());

            // Pages: every row lands on exactly one page.
            var st = MinePageStarts(24, 5, 11);
            Check(r, "pages: 24 game rows over the first page and two more", string.Join(",", st) == "0,5,16",
                  string.Join(",", st));
            var st0 = MinePageStarts(3, 5, 11);
            var stz = MinePageStarts(2, 0, 11);
            Check(r, "pages (control): a short set is one page; no room on the first moves every row on",
                  string.Join(",", st0) == "0" && string.Join(",", stz) == "0,0", string.Join(",", st0) + " | " + string.Join(",", stz));
        }

        private static bool Near(float a, float b) => Math.Abs(a - b) < 1e-4f;

        // ---- R22: the two claims and their mutants (harness-only) ----------------

        private static PlayStats PsOff(params int[] off)
        {
            var sb = new StringBuilder(@"{""state"":""ok"",""hits"":" + off.Length + @",""drawn"":" + off.Length
                                       + @",""on"":0,""off"":[");
            for (int i = 0; i < off.Length; i++) sb.Append(i == 0 ? "" : ",").Append(off[i].ToString(CultureInfo.InvariantCulture));
            sb.Append(@"],""act"":[");
            for (int i = 0; i < off.Length; i++) sb.Append(i == 0 ? "0" : ",0");
            sb.Append("]}");
            return ParsePlayStats(sb.ToString());
        }

        /// <summary>Claim (a): a press's place depends on its ms alone. The same
        /// -150 ms press sits at (-150 + 800) / 1200 over a narrow set and over a
        /// wide one, and 0 sits at 800 / 1200.</summary>
        private static bool AxisIsFixed(Func<IList<PlayStats>, TimingBar> compose, out string got)
        {
            var narrow = compose(new List<PlayStats> { PsOff(-150, 30) });
            var wide = compose(new List<PlayStats> { PsOff(-150, -790, 390) });
            float want = (-150f + 800f) / 1200f;
            got = "narrow=" + (narrow.X.Count > 0 ? narrow.X[0].ToString("F4", CultureInfo.InvariantCulture) : "none")
                  + " wide=" + (wide.X.Count > 0 ? wide.X[0].ToString("F4", CultureInfo.InvariantCulture) : "none")
                  + " want=" + want.ToString("F4", CultureInfo.InvariantCulture);
            return narrow.X.Count == 2 && wide.X.Count == 3 && Near(narrow.X[0], want) && Near(wide.X[0], want)
                   && Near(narrow.Zero, 800f / 1200f);
        }

        /// <summary>Claim (b): no press is dropped: every one is a line or is
        /// counted beyond an end (on the real bar: -1200 left, -150 and 30 lines,
        /// 700 and 2000 right). Where the ends are is claim (a)'s business.</summary>
        private static bool NoneDropped(Func<IList<PlayStats>, TimingBar> compose, out string got)
        {
            var b = compose(new List<PlayStats> { PsOff(-1200, -150, 30, 700, 2000) });
            got = "lines=" + b.X.Count + " left=" + b.Left + " right=" + b.Right + " of 5";
            return b.X.Count + b.Left + b.Right == 5 && b.X.Count == b.Act.Count;
        }

        /// <summary>Mutant (a): ComposeBar with its axis ends read from the drawn
        /// values (the lowest and highest offset) instead of BAR_LO_MS/BAR_HI_MS.</summary>
        private static TimingBar MutantRangeFromData(IList<PlayStats> games)
        {
            var b = new TimingBar();
            int lo = int.MaxValue, hi = int.MinValue;
            foreach (var p in games)
                if (p != null && p.HasBar)
                    foreach (int v in p.Off) { if (v < lo) lo = v; if (v > hi) hi = v; }
            foreach (var p in games)
            {
                if (p == null || !p.HasBar) continue;
                b.Games++;
                for (int i = 0; i < p.Off.Count; i++)
                {
                    int v = p.Off[i];
                    if (v < lo) { b.Left++; continue; }
                    if (v > hi) { b.Right++; continue; }
                    b.X.Add(hi == lo ? 0f : (v - lo) / (float)(hi - lo));
                    b.Act.Add(i < p.Act.Count && p.Act[i]);
                }
            }
            return b;
        }

        /// <summary>Mutant (b): ComposeBar that skips a press beyond either end
        /// without counting it.</summary>
        private static TimingBar MutantDropBeyond(IList<PlayStats> games)
        {
            var b = new TimingBar();
            foreach (var p in games)
            {
                if (p == null || !p.HasBar) continue;
                b.Games++;
                for (int i = 0; i < p.Off.Count; i++)
                {
                    int v = p.Off[i];
                    if (v < BAR_LO_MS || v > BAR_HI_MS) continue;
                    b.X.Add((v - BAR_LO_MS) / (float)(BAR_HI_MS - BAR_LO_MS));
                    b.Act.Add(i < p.Act.Count && p.Act[i]);
                }
            }
            return b;
        }
    }
}
