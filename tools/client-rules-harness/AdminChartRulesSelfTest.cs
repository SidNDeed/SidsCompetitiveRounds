using System;
using System.Globalization;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>ADMIN-UI-1 A3: the arithmetic of the admin drawings and the
    /// palette, as suite "admincharts". Every case prints what it measured.</summary>
    internal static partial class AdminChartRules
    {
        internal sealed class SelfTestResult { internal int Passed, Failed; internal readonly StringBuilder Report = new StringBuilder(); }

        private static int?[] A(params int[] v) { var a = new int?[v.Length]; for (int i = 0; i < v.Length; i++) a[i] = v[i] < 0 ? (int?)null : v[i]; return a; }
        private static string F(double v) { return Math.Round(v, 3).ToString("0.###", CultureInfo.InvariantCulture); }

        internal static SelfTestResult SelfTest()
        {
            var r = new SelfTestResult();

            string nice = "";
            foreach (int m in new[] { 0, 1, 2, 3, 4, 5, 7, 8, 9, 10, 11, 20, 21, 41, 99, 100, 101, 999, 10000, 10001 }) nice += (nice.Length > 0 ? " " : "") + m + ":" + NiceMax(m);
            Check(r, "scale: the top is the first tick at or above the maximum (0 has a top of 1; 10000 stands at the top of its own scale)",
                nice == "0:1 1:1 2:2 3:3 4:4 5:6 7:8 8:8 9:10 10:10 11:15 20:20 21:30 41:60 99:100 100:100 101:150 999:1000 10000:10000 10001:15000", nice);

            string ticks = string.Join(",", Ticks(0)) + "|" + string.Join(",", Ticks(1)) + "|" + string.Join(",", Ticks(4)) + "|" + string.Join(",", Ticks(7)) + "|" + string.Join(",", Ticks(10000));
            Check(r, "scale: ticks are whole numbers from 0 to the top", ticks == "0,1|0,1|0,1,2,3,4|0,2,4,6,8|0,5000,10000", ticks);

            bool atMost = true; string worst = "";
            for (int m = 0; m <= 20000; m += 7) { int n = Ticks(m).Length; if (n > 5 || n < 2 || Ticks(m)[n - 1] < m) { atMost = false; worst += m + " "; } }
            Check(r, "scale: every maximum to 20000 has two to five ticks and none of them is under its maximum", atMost, atMost ? "all" : worst);

            string big = NiceMax(int.MaxValue) + "," + Ticks(int.MaxValue).Length;
            Check(r, "scale: the largest whole number has a scale and it ends", big == "2147483647,3", big);

            string frac = F(Fraction(0, 10)) + "," + F(Fraction(5, 10)) + "," + F(Fraction(10, 10)) + "," + F(Fraction(11, 10)) + "," + F(Fraction(3, 0)) + "," + F(Fraction(-2, 10));
            Check(r, "scale: a value's share of the plot is between 0 and 1, and a scale of no height gives 0", frac == "0,0.5,1,1,0,0", frac);

            string draw = Drawable(3, A(1, 2, 3)) + "," + Drawable(3, A(1, 2)) + "," + Drawable(3, A(1, 2, 3), null) + "," + Drawable(0, A()) + "," + Drawable(3, new int?[0][]) + "," + Drawable(2, A(1, 2), A(0, -1)) + "," + Drawable(1, A(0));
            Check(r, "series: drawn when the axis is there and each series has its length; a missing array, an unequal one or an empty axis is not recorded; a null inside is drawn",
                draw == "True,False,False,False,False,True,True", draw);

            string max = Max(A(0, 0)) + "," + Max(A(-1, 7, -1)) + "," + Max(A(-1)) + "," + Max((int?[])null) + "," + Max(A(1), A(10000));
            Check(r, "series: the largest reading; 0 for all 0 and for no reading at all", max == "0,7,0,0,10000", max);

            var st = new[] { A(1, 0, -1, 2), A(2, 0, -1, -1), A(0, 0, -1, 3) };
            string tot = TotalAt(st, 0) + "," + TotalAt(st, 1) + "," + (TotalAt(st, 2).HasValue ? "x" : "null") + "," + TotalAt(st, 3) + "," + MaxTotal(st, 4) + "," + (TotalAt(st, 9).HasValue ? "x" : "null");
            Check(r, "stack: a column is the sum of the parts that were read; a column none of which was read has no height, not 0", tot == "3,0,null,5,5,null", tot);

            float[] lo, hi;
            StackAt(st, 0, 4, out lo, out hi);
            string stack = F(lo[0]) + "-" + F(hi[0]) + " " + F(lo[1]) + "-" + F(hi[1]) + " " + F(lo[2]) + "-" + F(hi[2]);
            StackAt(st, 3, 10, out lo, out hi);
            stack += " | " + F(lo[0]) + "-" + F(hi[0]) + " " + F(lo[1]) + "-" + F(hi[1]) + " " + F(lo[2]) + "-" + F(hi[2]);
            Check(r, "stack: the parts stand on one another in the series' order; a part of 0 or null has no height and lifts nothing",
                stack == "0-0.25 0.25-0.75 0.75-0.75 | 0-0.2 0.2-0.2 0.2-0.5", stack);

            string runs = "";
            foreach (var run in Runs(A(1, 2, -1, 3, -1, -1, 0, 5))) runs += run[0] + "-" + run[1] + " ";
            runs += "| " + Runs(A(-1, -1)).Count + " " + Runs(A(4)).Count + " " + Runs(null).Count;
            Check(r, "lines: a null ends a stretch, a lone reading is a stretch of one, a 0 is a reading", runs == "0-1 3-3 6-7 | 0 1 0", runs);

            string last = LastReading(A(1, 2, -1)) + "," + LastReading(A(-1)) + "," + LastReading(null) + "," + LastReading(A(0));
            Check(r, "lines: the newest reading that was taken", last == "1,-1,-1,0", last);

            string col = ColumnAt(0, 300, 30) + "," + ColumnAt(9.99, 300, 30) + "," + ColumnAt(10, 300, 30) + "," + ColumnAt(299.9, 300, 30) + "," + ColumnAt(300, 300, 30) + "," + ColumnAt(-0.1, 300, 30) + "," + ColumnAt(5, 0, 30) + "," + ColumnAt(5, 300, 0) + "," + ColumnAt(double.NaN, 300, 30) + "," + ColumnAt(150, 300, 1);
            Check(r, "pointer: the column under it; none outside the plot, in a plot of no width or over no columns", col == "0,0,1,29,-1,-1,-1,-1,-1,0", col);

            float l, rr; ColumnSpan(0, 4, 0.2f, out l, out rr); string span = F(l) + "-" + F(rr);
            ColumnSpan(3, 4, 0.2f, out l, out rr); span += " " + F(l) + "-" + F(rr);
            ColumnSpan(0, 1, 0f, out l, out rr); span += " " + F(l) + "-" + F(rr);
            Check(r, "columns: each has its slot, the gap shared by both sides", span == "0.025-0.225 0.775-0.975 0-1", span);

            string stride = LabelStride(30, 840, 64) + "," + LabelStride(168, 840, 64) + "," + LabelStride(12, 840, 64) + "," + LabelStride(5, 10, 64) + "," + LabelStride(0, 840, 64);
            Check(r, "axis: so many labels that two never touch", stride == "3,13,1,5,1", stride);
            string drawn = ""; for (int i = 0; i < 8; i++) if (LabelDrawn(i, 8, 3)) drawn += i + " ";
            drawn += "| " + LabelDrawn(0, 1, 1) + LabelDrawn(0, 0, 1) + LabelDrawn(1, 2, 0);
            Check(r, "axis: the last label always, then every k-th before it", drawn == "1 4 7 | TrueFalseTrue", drawn);

            // F2 (RULING-ADMIN-UI-LOOK1): the words' boxes of every block. A block is one plot
            // (columns or lines) or a twin (TwinParts), with its axis words under it.
            string twin = "";
            foreach (float th in new[] { 150f, 32f, 0f })
            {
                float tl, ty, tt; TwinParts(th, out tl, out ty, out tt);
                twin += (twin.Length > 0 ? " " : "") + F(tl) + "," + F(ty) + "," + F(tt);
            }
            Check(r, "words: a twin's lower plot, the upper's start and its height; the gap holds half a word and 2 px", twin == "69,81,69 11,21,11 0,0,0", twin);
            string meet = ""; int blocks = 0, boxes = 0;
            foreach (bool isTwin in new[] { false, true })
            foreach (float h in new[] { 8f, 20f, 29f, 32f, 48f, 60f, 90f, 120f, 150f, 200f, 260f, 400f })
            foreach (float w in new[] { 64f, 120f, 200f, 360f, 600f, 900f, 1400f })
            foreach (int peak in new[] { 0, 1, 2, 3, 7, 9, 20, 99, 123, 5000, 10000 })
            foreach (int n in new[] { 1, 2, 7, 14, 30, 90, 168 })
            foreach (int unit in new[] { 1, 24 })
            {
                var b = new System.Collections.Generic.List<float[]>();   // left, bottom, right, top
                if (isTwin)
                {
                    float lowH, highY0, highH; TwinParts(h, out lowH, out highY0, out highH);
                    var low = ScaleWords(peak / 3, 0f, lowH, true, -LabelH / 2f);
                    foreach (var s in low) b.Add(new[] { -ScaleLeft, s.Bottom, -ScaleLeft + ScaleW, s.Bottom + LabelH });
                    foreach (var s in ScaleWords(peak, highY0, highH, true, FloorOver(WordsTop(low)))) b.Add(new[] { -ScaleLeft, s.Bottom, -ScaleLeft + ScaleW, s.Bottom + LabelH });
                }
                else foreach (var s in ScaleWords(peak, 0f, h, false, -LabelH / 2f)) b.Add(new[] { -ScaleLeft, s.Bottom, -ScaleLeft + ScaleW, s.Bottom + LabelH });
                foreach (var a in AxisWords(n, w, unit)) b.Add(new[] { a.Left, -AxisH, a.Left + AxisW, -AxisH + LabelH });
                blocks++; boxes += b.Count;
                string at = (isTwin ? "twin" : "one") + " h" + F(h) + " w" + F(w) + " max" + peak + " n" + n + " unit" + unit + ": ";
                for (int i = 0; i < b.Count && meet.Length == 0; i++)
                {
                    var p = b[i];
                    if (p[0] < -ScaleLeft - 0.01f || p[2] > w + AxisReach + 0.01f || p[1] < -AxisH - 0.01f || p[3] > Math.Max(h, LabelH / 2f) + 0.01f)
                        meet = at + "the box at " + F(p[0]) + "," + F(p[1]) + " leaves the block";
                    for (int j = i + 1; j < b.Count && meet.Length == 0; j++)
                    {
                        var q = b[j];
                        bool apart = p[2] + LabelGap <= q[0] + 0.01f || q[2] + LabelGap <= p[0] + 0.01f || p[3] + LabelGap <= q[1] + 0.01f || q[3] + LabelGap <= p[1] + 0.01f;
                        if (!apart) meet = at + "the boxes at " + F(p[0]) + "," + F(p[1]) + " and " + F(q[0]) + "," + F(q[1]) + " meet";
                    }
                }
            }
            Check(r, "words: no two word boxes of a block meet (2 px apart at least) and each stands in its block, one plot or a twin, every size and reading",
                meet.Length == 0, meet.Length == 0 ? blocks + " blocks, " + boxes + " boxes" : meet);

            var contrast = new StringBuilder(); bool cOk = true;
            for (int i = 0; i < Series.Length; i++) { double c = Contrast(Series[i], Panel); if (c < 3.0) cOk = false; contrast.Append(F(c)).Append(' '); }
            Check(r, "palette: every colour's contrast over the panel is at least 3", cOk && Series.Length == 7, contrast.ToString().TrimEnd());

            string hex = ""; foreach (var c in Series) hex += ((int)Math.Round(c.R * 255)).ToString("X2") + ((int)Math.Round(c.G * 255)).ToString("X2") + ((int)Math.Round(c.B * 255)).ToString("X2") + " ";
            Check(r, "palette: the seven colours are the ruling's (the violet as T1's W10 has it)", hex == "64B5FF FFD94D 9682FF 6FD66F 5F6880 FF7070 F0A030 ", hex);
            string sets = "modes " + string.Join(",", ModeColours) + " groups " + string.Join(",", GroupColours) + " hours " + string.Join(",", HourColours) + " new " + string.Join(",", NewColours) + " months " + string.Join(",", MonthColours);
            Check(r, "palette: each drawing's colours by index into the seven; the moderator groups red, gold, blue, orange, violet, grey",
                sets == "modes 0,1,2,3,4 groups 5,1,0,6,2,4 hours 0,3 new 0,6 months 5" && ModeColours.Length == 5 && GroupColours.Length == 6, sets);
            foreach (Vision v in new[] { Vision.Usual, Vision.Protan, Vision.Deutan })
            {
                double least = double.MaxValue, near = double.MaxValue; string pair = "", side = "";
                foreach (var set in new[] { ModeColours, GroupColours, HourColours, NewColours })
                    for (int i = 0; i < set.Length; i++)
                        for (int j = i + 1; j < set.Length; j++)
                        {
                            double d = Distance(Series[set[i]], Series[set[j]], v);
                            if (d < least) { least = d; pair = set[i] + "/" + set[j]; }
                            if (j == i + 1 && d < near) { near = d; side = set[i] + "/" + set[j]; }
                        }
                // Any two can touch in a stack: a part between them is often 0.
                Check(r, "palette: two colours that touch in a drawing are at least 30 apart in CIELAB and any two of one drawing at least 10, " + v, near >= 30.0 && least >= 10.0,
                    "touching " + F(near) + " (" + side + "), any " + F(least) + " (" + pair + ")");
            }
            Check(r, "palette: the measure tells a pair that is too near (a colour and its neighbour by 0.02)", Distance(Series[0], new Rgb(0.412f, 0.710f, 1.000f), Vision.Usual) < 5.0, F(Distance(Series[0], new Rgb(0.412f, 0.710f, 1.000f), Vision.Usual)));
            Check(r, "palette: the contrast measure is 21 between black and white and 1 between a colour and itself", F(Contrast(new Rgb(0, 0, 0), new Rgb(1, 1, 1))) == "21" && F(Contrast(Panel, Panel)) == "1", F(Contrast(new Rgb(0, 0, 0), new Rgb(1, 1, 1))));
            return r;
        }

        private static void Check(SelfTestResult r, string name, bool ok, string got)
        {
            if (ok) r.Passed++; else r.Failed++;
            r.Report.Append(ok ? "PASS" : "FAIL").Append(" | case=").Append(name).Append(" | got=").Append(got).Append('\n');
        }
    }
}
