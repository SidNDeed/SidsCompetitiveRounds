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
        // FORM B (RULING-7): each game's `pstats` is a list, one part per player,
        // the asker's own ("1") first. Player "2"'s numbers (-333, +23, 9 shots)
        // are distinct from every number of "1"'s parts.
        private const string PS_B_OK =
            @"{""of"":""2"",""state"":""ok"",""cut"":0,""hits"":9,""drawn"":9,""on"":4,""off"":[-333,23],""act"":[1,0],""mid"":-333,""rx"":null,""rl"":[1900]}";
        private const string PS_GAME_OK =
            @"{""match_id"":""g1"",""scores"":{""1"":3,""2"":1},""pstats"":[{""of"":""1"",""state"":""ok"",""cut"":0,""hits"":5,""drawn"":5,""on"":2,""off"":[-150,-90,-1200,30,700],""act"":[1,1,0,0,0],""mid"":-90,""aim"":{""n"":10,""h"":[0,1,2,3,4,0,0,0,0,0,0,0,0,0,0,0]},""rx"":{""on"":[300,200,250],""first"":[500,400]},""cyc"":{""units"":[6,5,4],""mag"":[6,6,6]},""rl"":[1600,1700]},"
            + PS_B_OK + "]}";
        private const string PS_GAME_CUT =
            @"{""match_id"":""g2"",""scores"":{""1"":2,""2"":3},""pstats"":[{""of"":""1"",""state"":""ok"",""cut"":1,""hits"":70,""drawn"":64,""on"":1,""off"":[-60],""act"":[1],""mid"":-60,""rx"":null,""rl"":null},{""of"":""2"",""state"":""none""}]}";
        private const string PS_GAME_GONE =
            @"{""match_id"":""g3"",""scores"":{""1"":3,""2"":2},""pstats"":[{""of"":""1"",""state"":""gone""},{""of"":""2"",""state"":""gone""}]}";
        private const string PS_GAME_MODE =
            @"{""match_id"":""g4"",""scores"":{""1"":3,""2"":0},""pstats"":[{""of"":""1"",""state"":""mode""},{""of"":""2"",""state"":""mode""}]}";

        private static string PsBody(params string[] games)
            => @"{""v"":1,""kind"":""ranked"",""pstats_v"":2,""players"":[{""id"":""1"",""name"":""A""},{""id"":""2"",""name"":""B""}],""games"":["
               + string.Join(",", games) + @"],""truncated"":false,""games_omitted"":0}";

        internal static void PlayStatsCases(SelfTestResult r)
        {
            var e = Parse(PsBody(PS_GAME_OK, PS_GAME_CUT, PS_GAME_GONE, PS_GAME_MODE));
            bool four = e != null && e.Games.Count == 4;
            var lanes = four ? PlayLanes(e.Games) : new List<string>();
            Check(r, "pstats: the part's form word and the players' lanes parse, the asker's first",
                  e != null && e.PStatsV == PS_WIRE_V && string.Join(",", lanes) == "1,2"
                  && four && e.Games[0].PStats.Count == 2 && e.Games[0].PStats[1].Of == "2",
                  e == null ? "null" : e.PStatsV + " lanes=" + string.Join(",", lanes));
            var ok = four ? PartOf(e.Games[0], "1") : null;
            Check(r, "pstats: a game's offsets and forms are parallel and in order", ok != null && ok.HasBar
                  && string.Join(",", ok.Off) == "-150,-90,-1200,30,700" && ok.Act.Count == 5 && ok.Act[0] && ok.Act[1] && !ok.Act[2],
                  ok == null ? "null" : string.Join(",", ok.Off) + " act=" + ok.Act.Count);
            Check(r, "pstats: counts, aim, reaction, cycles and reloads parse", ok != null && ok.Hits == 5 && ok.Drawn == 5
                  && ok.On == 2 && ok.HasAim && ok.AimN == 10 && ok.AimH[4] == 4 && ok.HasRx && ok.RxOn.Count == 3
                  && ok.RxFirst.Count == 2 && ok.HasCyc && ok.CycUnits.Count == 3 && ok.HasRl && ok.Rl.Count == 2,
                  ok == null ? "null" : ok.Hits + "/" + ok.Drawn + "/" + ok.On + " aim=" + ok.AimN);
            var cut = four ? PartOf(e.Games[1], "1") : null;
            Check(r, "pstats: a cut game keeps its bar and says it was cut; null lists read as not measured",
                  cut != null && cut.HasBar && cut.Cut && cut.Hits == 70 && cut.Drawn == 64 && !cut.HasRx && !cut.HasRl && !cut.HasAim,
                  cut == null ? "null" : cut.Cut + " rx=" + cut.HasRx + " rl=" + cut.HasRl);
            var gone = four ? PartOf(e.Games[2], "1") : null;
            var mode = four ? PartOf(e.Games[3], "1") : null;
            Check(r, "pstats: a past-retention game and a mode game draw no bar",
                  gone != null && gone.State == PS_GONE && !gone.HasBar && gone.Hits == null
                  && mode != null && mode.State == PS_MODE && !mode.HasBar && mode.Hits == null,
                  (gone == null ? "null" : gone.State) + " " + (mode == null ? "null" : mode.State));

            // The set bar of lane "1": only its two games with a bar; the -1200 and +700 presses are counted at the ends.
            var parts = four ? PartsOf(e.Games, "1") : new List<PlayStats>();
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
                  plain != null && plain.PStatsV == 0 && plain.Games.Count == 1 && plain.Games[0].PStats == null
                  && PlayLanes(plain.Games).Count == 0,
                  plain == null ? "null" : plain.PStatsV.ToString());

            // FORM B: each lane reads its own player's parts only, found by name.
            var other = four ? PartsOf(e.Games, "2") : new List<PlayStats>();
            var ob = ComposeBar(other);
            Check(r, "pstats B: each lane reads only its own player's parts",
                  ob.Games == 1 && ob.Hits == 9 && ob.On == 4 && ob.Mid == -333 && ob.X.Count == 2
                  && !bar.X.Contains((-333f + 800f) / 1200f) && bar.Mid == -90 && Gather(other, p => p.Rl, p => p.HasRl).Count == 1,
                  "lane2 games=" + ob.Games + " hits=" + ob.Hits + " mid=" + ob.Mid + " | lane1 mid=" + bar.Mid);
            var noneB = four ? PartOf(e.Games[1], "2") : null;
            Check(r, "pstats B: one player's missing part never blanks the other's (T5 per player)",
                  noneB != null && noneB.State == PS_NONE && !noneB.HasBar && cut != null && cut.HasBar
                  && PartOf(Parse(PsBody(@"{""match_id"":""g9"",""pstats"":[{""of"":""1"",""state"":""mode""}]}")).Games[0], "2") == null,
                  (noneB == null ? "null" : noneB.State) + " / lane1 " + (cut == null ? "null" : cut.State));
            var many = new StringBuilder("[");
            for (int i = 0; i < 12; i++) many.Append(i == 0 ? "" : ",").Append(@"{""of"":""p" + i + @""",""state"":""mode""}");
            many.Append(@",{""state"":""ok""},{""of"":""p0"",""state"":""ok""}]");
            var capped = ParsePlayParts(many.ToString());
            var dup = ParsePlayParts(@"[{""of"":""1"",""state"":""mode""},{""of"":""1"",""state"":""ok"",""off"":[-5]},{""state"":""ok""}]");
            Check(r, "pstats B: at most 8 parts; an unnamed or repeated part is not read",
                  capped != null && capped.Count == PS_PARTS_CAP && dup != null && dup.Count == 1 && dup[0].State == PS_MODE,
                  (capped == null ? "null" : capped.Count.ToString()) + " dup=" + (dup == null ? "null" : dup.Count.ToString()));
            var formA = Parse(@"{""v"":1,""pstats_v"":1,""players"":[],""games"":[{""match_id"":""g1"",""pstats"":{""state"":""ok"",""off"":[-5]}}]}");
            Check(r, "pstats B (control): a first-form body (one object per game) reads as no part",
                  formA != null && formA.Games.Count == 1 && formA.Games[0].PStats == null && PlayLanes(formA.Games).Count == 0,
                  formA == null ? "null" : (formA.Games[0].PStats == null ? "no part" : "PART READ"));

            // FORM B mutant: a lane read by its place in the list instead of its name.
            var shuffled = Parse(PsBody(@"{""match_id"":""h1"",""pstats"":[" + PS_B_OK + "]}", PS_GAME_OK));
            string gReal, gMut;
            bool real = OwnPartsOnly(shuffled, PartsOf, out gReal), mut = OwnPartsOnly(shuffled, MutantPartsByPlace, out gMut);
            Check(r, "pstats B mutant: a lane read by place, not by name, reds the own-parts claim (control green)",
                  real && !mut, "real " + gReal + " | mutant " + (mut ? "STAYED GREEN " : "red as required ") + gMut);

            // Pages: every row lands on exactly one page.
            var st = MinePageStarts(24, 5, 11);
            Check(r, "pages: 24 game rows over the first page and two more", string.Join(",", st) == "0,5,16",
                  string.Join(",", st));
            var st0 = MinePageStarts(3, 5, 11);
            var stz = MinePageStarts(2, 0, 11);
            Check(r, "pages (control): a short set is one page; no room on the first moves every row on",
                  string.Join(",", st0) == "0" && string.Join(",", stz) == "0,0", string.Join(",", st0) + " | " + string.Join(",", stz));

            // T12 client part: RULING-11 (ii), RULING-12 (a), RULING-11 (iii), RULING-10/11 (the stream).
            Check(r, "aim (ii): the record's mrad reads as degrees with one decimal",
                  AimDegrees(0) == "0.0" && AimDegrees(5) == "0.3" && AimDegrees(10) == "0.6" && AimDegrees(20) == "1.1"
                  && AimDegrees(2000) == "114.6",
                  AimDegrees(0) + " " + AimDegrees(5) + " " + AimDegrees(10) + " " + AimDegrees(20) + " " + AimDegrees(2000));
            var mAct = PressMarkSegments(100f, 56f, true);
            var mNot = PressMarkSegments(100f, 56f, false);
            var kAct = PressMarkSegments(0f, 18f, true);
            var kNot = PressMarkSegments(0f, 18f, false);
            bool laneShape = mAct.Count == 1 && Near(mAct[0][0], 103f) && Near(mAct[0][1], 50f)
                             && mNot.Count == 2 && Near(mNot[0][0], 103f) && mNot[0][0] + mNot[0][1] < 128f
                             && mNot[1][0] > 128f && Near(mNot[1][0] + mNot[1][1], 153f);
            bool keyShape = kAct.Count == 1 && kNot.Count == 2 && kNot[0][0] + kNot[0][1] < 9f && kNot[1][0] > 9f
                            && Near(kNot[0][1], kNot[1][1]) && Near(mNot[0][1], mNot[1][1]);
            Check(r, "mark (a): one shape per state, the lane's and the key's: active one full line, not active the same line broken in its middle",
                  laneShape && keyShape,
                  "lane act=" + mAct.Count + " not=" + mNot.Count + " key act=" + kAct.Count + " not=" + kNot.Count);
            Func<string, float> mono = s => s.Length * 10f;
            var two = HeadRows("Aim back on the other player", mono, 150f, 2);
            var cutHead = HeadRows("Abcdefghijklmnopqrst", mono, 80f, 2);
            var one = HeadRows("Reload time", mono, 150f, 2);
            bool inside = true;
            foreach (var row in two) inside &= mono(row) <= 150f;
            foreach (var row in cutHead) inside &= mono(row) <= 80f;
            Check(r, "head (iii): a tile's head wraps by words into two rows, none wider than the tile",
                  two.Count == 2 && two[0] == "Aim back on the" && two[1] == "other player" && inside,
                  string.Join(" | ", two.ToArray()));
            Check(r, "head (iii): a word wider than a row is split and a third row ends the second with dots, never past the edge",
                  cutHead.Count == 2 && cutHead[0] == "Abcdefgh" && cutHead[1].EndsWith("...") && inside,
                  string.Join(" | ", cutHead.ToArray()));
            Check(r, "head (iii) (control): a short head is one row, unchanged",
                  one.Count == 1 && one[0] == "Reload time", string.Join(" | ", one.ToArray()));
            int withPart = BroadcastMinePages(e), noPart = BroadcastMinePages(plain), firstForm = BroadcastMinePages(formA);
            Check(r, "stream: the set page is one page when the body carries the part, none without it",
                  withPart == 1 && noPart == 0 && firstForm == 0, withPart + "/" + noPart + "/" + firstForm);
            float dMine = BroadcastDwellOf(6, 6, 1, 12f), dBefore = BroadcastDwellOf(5, 6, 1, 12f), dAfter = BroadcastDwellOf(7, 6, 1, 12f);
            float dNone = BroadcastDwellOf(6, 6, 0, 12f), dDefault = BroadcastDwellOf(6, 6, 1, 0f);
            Check(r, "stream: the set page stays twice the standard page time, every other page once",
                  BROADCAST_MINE_PAGE_TIMES == 2f && dMine == 24f && dBefore == 12f && dAfter == 12f && dNone == 12f
                  && dDefault == 2f * BROADCAST_PAGE_SECONDS,
                  dMine + "/" + dBefore + "/" + dAfter + "/" + dNone + "/" + dDefault);

            // QUESTION-8 (B), RULING-14: the stream's scale. The body at 1920x1080 is the view's
            // (40, 112, 1840, 896); the set page is 300 + 10 + 230 high at scale 1.
            float kHd = StreamPageScale(40f, 112f, 1840f, 896f, 540f, 1920f, 1080f);
            Check(r, "stream scale: at the broadcast's 1920x1080 the set page draws under its own scale, inside the body and the frame",
                  STREAM_MINE_SCALE == 1.6f && kHd == STREAM_MINE_SCALE && StreamPageFits(40f, 112f, 1840f, 896f, 540f, kHd, 1920f, 1080f),
                  "k=" + kHd.ToString(CultureInfo.InvariantCulture) + " page=" + (540f * kHd).ToString(CultureInfo.InvariantCulture) + " of 896");
            bool cutAt2 = StreamPageFits(40f, 112f, 1840f, 896f, 540f, 2f, 1920f, 1080f);
            bool rowsToo = StreamPageFits(40f, 112f, 1840f, 896f, 540f + 30f + 120f, STREAM_MINE_SCALE, 1920f, 1080f);
            float kSmall = StreamPageScale(24f, 112f, 1232f, 536f, 540f, 1280f, 720f);
            Check(r, "stream scale mutants: a scale the body cannot hold, or the game rows drawn too, is refused; a small window draws at 1",
                  !cutAt2 && !rowsToo && kSmall == 1f,
                  "x2 " + (cutAt2 ? "FITS" : "refused") + " rows " + (rowsToo ? "FIT" : "refused") + " 1280x720 k=" + kSmall.ToString(CultureInfo.InvariantCulture));

            // RULING-16 F-A: one top for both players' aim pictures. Side 1: 8 of 10 in one
            // bin (largest share 0.8); side 2: 20 volleys spread, largest share 6/20 = 0.3.
            var peaked = new long[PS_AIM_BINS];
            peaked[1] = 8; peaked[2] = 2;
            var flat = new long[PS_AIM_BINS];
            flat[1] = 4; flat[2] = 6; flat[3] = 6; flat[4] = 4;
            var pair = new List<long[]> { peaked, flat };
            string gotReal, gotMut;
            bool oneTop = OneTopHolds(AimFractions(pair), out gotReal);
            bool mutTop = OneTopHolds(MutantAimOwnTop(pair), out gotMut);
            Check(r, "aim F-A: both players' aim pictures stand on one top: the flatter side's tallest bar is lower by the ratio of the two largest shares",
                  oneTop, gotReal);
            Check(r, "aim F-A mutant: each side drawn against its own top reds the one-top claim (control green)",
                  oneTop && !mutTop, "real " + gotReal + " | mutant " + (mutTop ? "STAYED GREEN " : "red as required ") + gotMut);
            var noAim = AimFractions(new List<long[]> { null, new long[PS_AIM_BINS], flat });
            Check(r, "aim F-A (control): a side with no histogram, or a total of zero, draws nothing",
                  noAim.Count == 3 && noAim[0] == null && noAim[1] == null && noAim[2] != null && Near(Max(noAim[2]), 1f),
                  noAim.Count + " " + (noAim[0] == null) + " " + (noAim[1] == null) + " " + (noAim[2] == null ? "null" : Max(noAim[2]).ToString(CultureInfo.InvariantCulture)));

            // RULING-16 F-G: the shared middle vectors, also read by the server's test.
            string vecPath = MiddleVectorsPath();
            var vecs = vecPath == null ? new List<string[]>() : MiddleVectors(vecPath);
            string vecBad = "";
            foreach (var v in vecs)
            {
                int? got = LowerMiddle(VectorValues(v[1]));
                string g = got.HasValue ? got.Value.ToString(CultureInfo.InvariantCulture) : "none";
                if (g != v[2]) vecBad += " " + v[0] + "=" + g;
            }
            bool mutVec = true;
            foreach (var v in vecs)
            {
                int? got = MutantUpperMiddle(VectorValues(v[1]));
                string g = got.HasValue ? got.Value.ToString(CultureInfo.InvariantCulture) : "none";
                mutVec &= g == v[2];
            }
            Check(r, "middle F-G: the client's middle gives each shared vector's value",
                  vecs.Count >= 7 && vecBad.Length == 0,
                  (vecPath == null ? "no vector file" : vecs.Count + " vectors") + (vecBad.Length == 0 ? "" : " differ:" + vecBad));
            Check(r, "middle F-G mutant: the upper middle reds the shared vectors (control green)",
                  vecs.Count >= 7 && vecBad.Length == 0 && !mutVec, mutVec ? "mutant STAYED GREEN" : "mutant red as required");

            // RULING-17 FIX 1: the lanes come from the games' players, not from the parts that arrived.
            string gLnAsk, gLnOther, gLnBoth, gLnMutA, gLnMutB;
            bool lnAsk = UnreadKeepsLanes(MineLanes, BroadcastMinePages, "asker", out gLnAsk);
            bool lnOther = UnreadKeepsLanes(MineLanes, BroadcastMinePages, "other", out gLnOther);
            bool lnBoth = UnreadKeepsLanes(MineLanes, BroadcastMinePages, "both", out gLnBoth);
            bool lnMutA = UnreadKeepsLanes(MutantLanesFromParts, BroadcastMinePages, "both", out gLnMutA);
            bool lnMutB = UnreadKeepsLanes(MineLanes, MutantStreamOwnCondition, "both", out gLnMutB);
            Check(r, "lanes FIX 1: a one-game set with the asker's record unread keeps two lanes; the other lane's numbers are the plain set's; the stream shows the page as F5 builds it",
                  lnAsk, gLnAsk);
            Check(r, "lanes FIX 1: a one-game set with the other player's record unread keeps two lanes; the asker's numbers are the plain set's; the stream shows the page as F5 builds it",
                  lnOther, gLnOther);
            Check(r, "lanes FIX 1: a one-game set with both records unread keeps two lanes, neither with a part; the stream shows the page as F5 builds it",
                  lnBoth, gLnBoth);
            Check(r, "lanes FIX 1 mutant (a): lanes from the parts that arrived red the both-unread set (control green)",
                  lnBoth && !lnMutA, "real " + gLnBoth + " | mutant " + (lnMutA ? "STAYED GREEN " : "red as required ") + gLnMutA);
            Check(r, "lanes FIX 1 mutant (b): the stream deciding by its own condition reds the both-unread set (control green)",
                  lnBoth && !lnMutB, "real " + gLnBoth + " | mutant " + (lnMutB ? "STAYED GREEN " : "red as required ") + gLnMutB);

            // RULING-17 FIX 2: a cycle list the server left out (nothing measured) reads as none, never as 0;
            // the two lists stand apart (D7).
            string gCyc, gCycMut;
            bool cycApart = CycListsApart(ParsePlayStats, out gCyc);
            bool cycMut = CycListsApart(MutantParseCycCut, out gCycMut);
            Check(r, "cyc FIX 2: the units and magazine lists parse apart, neither cut to the other; a list left out reads as no middle, never 0",
                  cycApart, gCyc);
            Check(r, "cyc FIX 2 mutant: the lists cut to a common length red the apart claim (control green)",
                  cycApart && !cycMut, "real " + gCyc + " | mutant " + (cycMut ? "STAYED GREEN " : "red as required ") + gCycMut);

            // RULING-17 FIX 5: a part whose record counted 12 volleys but whose bins hold 9: the number beside the
            // picture is the 9 the shares are over.
            var aimPart = ParsePlayStats(@"{""state"":""ok"",""aim"":{""n"":12,""h"":[0,4,5,0,0,0,0,0,0,0,0,0,0,0,0,0]}}");
            int aimCounted;
            var aimSum = GatherAim(new List<PlayStats> { aimPart }, out aimCounted);
            var aimShares = AimFractions(new List<long[]> { aimSum });
            long aimShown = AimTotal(aimSum);
            bool sharesOverShown = aimShares[0] != null && Near(aimShares[0][1] * 5f / aimShown, 4f / aimShown)
                                   && Near(aimShares[0][2], 1f) && AimTotal(null) == 0;
            Check(r, "aim FIX 5: the number beside the aim picture is its bin sum, the sum the shares are over, not the record's volley count",
                  aimCounted == 12 && aimShown == 9 && sharesOverShown,
                  "record count " + aimCounted + " bin sum " + aimShown + " shares " + (sharesOverShown ? "over the bin sum" : "NOT over it"));
        }

        /// <summary>`cyc` with three unit counts and one magazine size: both lists whole; `cyc` with the
        /// units only: no magazine middle (the tile's absence form, never "of 0").</summary>
        private static bool CycListsApart(Func<string, PlayStats> parse, out string got)
        {
            var both = parse(@"{""state"":""ok"",""cyc"":{""units"":[6,5,4],""mag"":[6]}}");
            var unitsOnly = parse(@"{""state"":""ok"",""cyc"":{""units"":[4]}}");
            got = "parse failed";
            if (both == null || unitsOnly == null) return false;
            int? magMid = LowerMiddle(unitsOnly.CycMag);
            got = "units=" + string.Join(",", both.CycUnits.ConvertAll(x => x.ToString(CultureInfo.InvariantCulture)).ToArray())
                  + " mag=" + string.Join(",", both.CycMag.ConvertAll(x => x.ToString(CultureInfo.InvariantCulture)).ToArray())
                  + " | units only: mag middle " + (magMid.HasValue ? magMid.Value.ToString(CultureInfo.InvariantCulture) : "none");
            return both.HasCyc && both.CycUnits.Count == 3 && both.CycMag.Count == 1 && LowerMiddle(both.CycUnits) == 5
                   && unitsOnly.HasCyc && unitsOnly.CycUnits.Count == 1 && unitsOnly.CycMag.Count == 0 && !magMid.HasValue;
        }

        // RULING-17 FIX 2 mutant: the parse before the fix, both lists cut to their common length.
        private static PlayStats MutantParseCycCut(string obj)
        {
            var p = ParsePlayStats(obj);
            if (p == null) return null;
            int n = Math.Min(p.CycUnits.Count, p.CycMag.Count);
            if (p.CycUnits.Count > n) p.CycUnits.RemoveRange(n, p.CycUnits.Count - n);
            if (p.CycMag.Count > n) p.CycMag.RemoveRange(n, p.CycMag.Count - n);
            return p;
        }

        // RULING-17 FIX 1: one-game sets of players "1" (the asker) and "2": both records read, or one or both
        // records unread (the server then sends no part for that player, RULING-16 F-E).
        private const string PS_A_OK =
            @"{""of"":""1"",""state"":""ok"",""cut"":0,""hits"":5,""drawn"":5,""on"":2,""off"":[-150,-90],""act"":[1,0],""mid"":-150}";

        private static string OneGameBody(string parts)
            => PsBody(@"{""match_id"":""u1"",""scores"":{""1"":3,""2"":1},""pstats"":[" + parts + "]}");

        private static string BarText(TimingBar b)
        {
            var xs = new List<string>();
            foreach (float x in b.X) xs.Add(x.ToString("F4", CultureInfo.InvariantCulture));
            var acts = new List<string>();
            foreach (bool a in b.Act) acts.Add(a ? "1" : "0");
            return b.Games + "/" + (b.Hits.HasValue ? b.Hits.Value.ToString(CultureInfo.InvariantCulture) : "null") + "/" + b.Drawn
                   + "/" + b.On + "/" + (b.Mid.HasValue ? b.Mid.Value.ToString(CultureInfo.InvariantCulture) : "null")
                   + "/" + string.Join(",", xs.ToArray()) + "/" + string.Join(",", acts.ToArray());
        }

        /// <summary>`which` record unread ("asker", "other" or "both"): two lanes, "1" and "2"; the unread
        /// player has no part (the page's words for a missing part); the read player's set bar is the plain
        /// set's; the stream's page count equals the page F5 builds from the same lanes, and the page stands.</summary>
        private static bool UnreadKeepsLanes(Func<Envelope, List<string>> lanesOf, Func<Envelope, int> stream,
                                             string which, out string got)
        {
            var plainSet = Parse(OneGameBody(PS_A_OK + "," + PS_B_OK));
            string arrived = which == "asker" ? PS_B_OK : which == "other" ? PS_A_OK : "";
            var env = Parse(OneGameBody(arrived));
            got = which + ": parse failed";
            if (plainSet == null || env == null || env.Games.Count != 1 || plainSet.Games.Count != 1) return false;
            var lanes = lanesOf(env);
            bool ok = lanes.Count == 2 && lanes.Contains("1") && lanes.Contains("2");
            string same = "";
            foreach (string id in new[] { "1", "2" })
            {
                bool unread = which == "both" || (which == "asker" ? id == "1" : id == "2");
                var part = PartOf(env.Games[0], id);
                if (unread) ok &= part == null;
                else
                {
                    string now = BarText(ComposeBar(PartsOf(env.Games, id))), was = BarText(ComposeBar(PartsOf(plainSet.Games, id)));
                    ok &= part != null && now == was;
                    same += " lane " + id + (now == was ? " as plain" : " DIFFERS " + now + " vs " + was);
                }
            }
            int f5 = lanes.Count > 0 ? 1 : 0, shown = stream(env);
            ok &= shown == f5 && f5 == 1;
            got = which + ": lanes=" + string.Join(",", lanes.ToArray()) + " stream=" + shown + " f5=" + f5 + same;
            return ok;
        }

        // RULING-17 FIX 1 mutant (a): the rule before the fix, the lanes from the parts that arrived only.
        private static List<string> MutantLanesFromParts(Envelope env)
        {
            var ids = new List<string>();
            if (env == null || env.PStatsV != PS_WIRE_V) return ids;
            foreach (var g in env.Games)
            {
                if (g == null || g.PStats == null) continue;
                foreach (var p in g.PStats)
                    if (!ids.Contains(p.Of)) ids.Add(p.Of);
            }
            return ids;
        }

        // RULING-17 FIX 1 mutant (b): the stream deciding the page by a condition of its own (the line before the fix).
        private static int MutantStreamOwnCondition(Envelope env)
            => env != null && env.PStatsV == PS_WIRE_V && MutantLanesFromParts(env).Count > 0 ? 1 : 0;

        private static float Max(float[] xs)
        {
            float m = 0f;
            foreach (float x in xs) if (x > m) m = x;
            return m;
        }

        // F-A's claim over a pair of fractions: side 1's tallest bar is the whole height and
        // side 2's stands at 0.3 / 0.8 of it (each bar its own share against the one top).
        private static bool OneTopHolds(List<float[]> f, out string got)
        {
            got = f == null || f.Count != 2 || f[0] == null || f[1] == null ? "null"
                : Max(f[0]).ToString("F3", CultureInfo.InvariantCulture) + "/" + Max(f[1]).ToString("F3", CultureInfo.InvariantCulture);
            return got != "null" && Near(Max(f[0]), 1f) && Math.Abs(Max(f[1]) - 0.3f / 0.8f) < 1e-4f
                   && Math.Abs(f[1][1] - 0.2f / 0.8f) < 1e-4f && Math.Abs(f[0][2] - 0.2f / 0.8f) < 1e-4f;
        }

        // F-A mutant: each side scaled to its own largest bin (the drawing before RULING-16).
        private static List<float[]> MutantAimOwnTop(IList<long[]> sides)
        {
            var outF = new List<float[]>();
            foreach (var h in sides)
            {
                long max = 0;
                if (h != null) foreach (long v in h) if (v > max) max = v;
                if (h == null || max <= 0) { outF.Add(null); continue; }
                var f = new float[h.Length];
                for (int i = 0; i < h.Length; i++) f[i] = h[i] / (float)max;
                outF.Add(f);
            }
            return outF;
        }

        // F-G mutant: the upper middle of the sorted list.
        private static int? MutantUpperMiddle(IList<int> xs)
        {
            if (xs == null || xs.Count == 0) return null;
            var s = new List<int>(xs);
            s.Sort();
            return s[s.Count / 2];
        }

        private static string MiddleVectorsPath()
        {
            foreach (string start in new[] { System.IO.Directory.GetCurrentDirectory(), AppContext.BaseDirectory })
            {
                var d = new System.IO.DirectoryInfo(start);
                while (d != null)
                {
                    string p = System.IO.Path.Combine(d.FullName, "tools", "client-rules-harness", "middle-vectors.txt");
                    if (System.IO.File.Exists(p)) return p;
                    d = d.Parent;
                }
            }
            return null;
        }

        // One vector per line, "name | values | middle"; a line starting with # is a comment.
        private static List<string[]> MiddleVectors(string path)
        {
            var outV = new List<string[]>();
            foreach (string line in System.IO.File.ReadAllLines(path))
            {
                if (line.Trim().Length == 0 || line.TrimStart().StartsWith("#")) continue;
                var cells = line.Split('|');
                if (cells.Length != 3) continue;
                outV.Add(new[] { cells[0].Trim(), cells[1].Trim(), cells[2].Trim() });
            }
            return outV;
        }

        private static List<int> VectorValues(string cell)
        {
            var xs = new List<int>();
            foreach (string t in cell.Split(new[] { ' ' }, StringSplitOptions.RemoveEmptyEntries))
                xs.Add(int.Parse(t, NumberStyles.AllowLeadingSign, CultureInfo.InvariantCulture));
            return xs;
        }

        private static bool Near(float a, float b) => Math.Abs(a - b) < 1e-4f;

        // ---- FORM B: the own-parts claim and its mutant (harness-only) -----------

        /// <summary>The claim: every part a lane is given names that lane's player.</summary>
        private static bool OwnPartsOnly(Envelope env, Func<IList<Game>, string, List<PlayStats>> partsOf, out string got)
        {
            got = "";
            if (env == null) { got = "null"; return false; }
            bool ok = true;
            foreach (string id in PlayLanes(env.Games))
                foreach (var p in partsOf(env.Games, id))
                    if (p != null && p.Of != id) { ok = false; got += id + "<-" + p.Of + " "; }
            if (ok) got = "every lane holds its own player's parts";
            return ok;
        }

        /// <summary>Mutant: a lane's parts taken by the lane's place in each
        /// game's list, not by the part's name.</summary>
        private static List<PlayStats> MutantPartsByPlace(IList<Game> games, string of)
        {
            int idx = PlayLanes(games).IndexOf(of);
            var list = new List<PlayStats>();
            foreach (var g in games)
                list.Add(g != null && g.PStats != null && idx >= 0 && idx < g.PStats.Count ? g.PStats[idx] : null);
            return list;
        }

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
