using System;
using System.Collections.Generic;

namespace CompetitiveRounds
{
    /// <summary>The arithmetic of the admin pages' drawings (AdminCharts.cs draws
    /// the answers): the scale and its ticks, stacking, the lines' gaps, the
    /// column under a pointer, and the palette with its contrast and
    /// colour-vision measures. Unity-free, so the client harness runs it (suite
    /// "admincharts"). A null in a series is a reading that was not taken: it is
    /// never a 0, and a missing or unequal array makes the block not recorded.</summary>
    internal static partial class AdminChartRules
    {
        // ---- what can be drawn --------------------------------------------

        /// <summary>A block is drawn when its axis is there, is not empty, and
        /// every series of it is there with the axis's length. Anything else is
        /// "not recorded yet" in the block's place.</summary>
        internal static bool Drawable(int axisLength, params int?[][] series)
        {
            if (axisLength <= 0 || series == null || series.Length == 0) return false;
            for (int i = 0; i < series.Length; i++)
                if (series[i] == null || series[i].Length != axisLength) return false;
            return true;
        }

        // ---- scale --------------------------------------------------------

        /// <summary>The step between two ticks: the smallest of 1, 2, 5 times a
        /// power of ten that reaches the maximum in at most four steps.</summary>
        internal static int NiceStep(int max)
        {
            if (max < 1) return 1;
            long step = 1;
            int[] mult = { 1, 2, 5 };
            for (long p = 1; p <= 1000000000L; p *= 10)
                for (int m = 0; m < mult.Length; m++)
                {
                    step = mult[m] * p;
                    if (step * 4 >= max) return (int)Math.Min(step, int.MaxValue);
                }
            return (int)Math.Min(step, int.MaxValue);
        }

        /// <summary>The top of the scale: the first tick at or above the
        /// maximum, and 1 for an all-zero series (never a scale of no height).</summary>
        internal static int NiceMax(int max)
        {
            if (max < 1) return 1;
            long step = NiceStep(max);
            long top = ((max + step - 1) / step) * step;
            return (int)Math.Min(top, int.MaxValue);
        }

        /// <summary>The tick values from 0 to the top, whole numbers alone.</summary>
        internal static int[] Ticks(int max)
        {
            int top = NiceMax(max);
            int step = max < 1 ? 1 : NiceStep(max);
            var list = new List<int>();
            for (long v = 0; v <= top; v += step) list.Add((int)v);
            return list.ToArray();
        }

        internal static float Fraction(int value, int top)
        {
            if (top <= 0 || value <= 0) return 0f;
            return value >= top ? 1f : (float)value / top;
        }

        // ---- series -------------------------------------------------------

        /// <summary>The largest reading of the series given; 0 when none was taken.</summary>
        internal static int Max(params int?[][] series)
        {
            int best = 0;
            if (series == null) return best;
            for (int s = 0; s < series.Length; s++)
            {
                if (series[s] == null) continue;
                for (int i = 0; i < series[s].Length; i++)
                    if (series[s][i].HasValue && series[s][i].Value > best) best = series[s][i].Value;
            }
            return best;
        }

        /// <summary>A column's whole height: the sum of the parts that were
        /// measured, null when none of them was.</summary>
        internal static int? TotalAt(int?[][] series, int i)
        {
            if (series == null) return null;
            long sum = 0; bool any = false;
            for (int s = 0; s < series.Length; s++)
            {
                if (series[s] == null || i < 0 || i >= series[s].Length || !series[s][i].HasValue) continue;
                any = true;
                sum += Math.Max(0, series[s][i].Value);
            }
            return any ? (int?)(int)Math.Min(sum, int.MaxValue) : null;
        }

        internal static int MaxTotal(int?[][] series, int length)
        {
            int best = 0;
            for (int i = 0; i < length; i++) { int? t = TotalAt(series, i); if (t.HasValue && t.Value > best) best = t.Value; }
            return best;
        }

        /// <summary>Where each part of column i begins and ends, as fractions of
        /// the plot: bottom[s] and top[s]; a part that was not measured or is 0
        /// has no height. The parts stand on one another in the series' order.</summary>
        internal static void StackAt(int?[][] series, int i, int top, out float[] bottom, out float[] upper)
        {
            int n = series == null ? 0 : series.Length;
            bottom = new float[n]; upper = new float[n];
            long at = 0;
            for (int s = 0; s < n; s++)
            {
                int v = series[s] != null && i >= 0 && i < series[s].Length && series[s][i].HasValue ? Math.Max(0, series[s][i].Value) : 0;
                bottom[s] = Fraction((int)Math.Min(at, int.MaxValue), top);
                at += v;
                upper[s] = Fraction((int)Math.Min(at, int.MaxValue), top);
            }
        }

        /// <summary>The unbroken stretches of a line: pairs of the first and the
        /// last index. A null ends a stretch; a lone reading is a stretch of one.</summary>
        internal static List<int[]> Runs(int?[] values)
        {
            var runs = new List<int[]>();
            if (values == null) return runs;
            int start = -1;
            for (int i = 0; i < values.Length; i++)
            {
                if (values[i].HasValue) { if (start < 0) start = i; }
                else if (start >= 0) { runs.Add(new[] { start, i - 1 }); start = -1; }
            }
            if (start >= 0) runs.Add(new[] { start, values.Length - 1 });
            return runs;
        }

        /// <summary>The index of the newest reading that was taken; -1 for none.</summary>
        internal static int LastReading(int?[] values)
        {
            if (values == null) return -1;
            for (int i = values.Length - 1; i >= 0; i--) if (values[i].HasValue) return i;
            return -1;
        }

        /// <summary>The column a pointer at x stands over in a plot of `width`
        /// with n columns; -1 outside it.</summary>
        internal static int ColumnAt(double x, double width, int n)
        {
            if (n <= 0 || width <= 0 || double.IsNaN(x) || x < 0 || x >= width) return -1;
            int c = (int)Math.Floor(x * n / width);
            return c < 0 ? -1 : c >= n ? n - 1 : c;
        }

        /// <summary>Column i's left and right edge as fractions of the plot, a
        /// share `gap` of its slot left empty between two columns.</summary>
        internal static void ColumnSpan(int i, int n, float gap, out float left, out float right)
        {
            float slot = n > 0 ? 1f / n : 0f;
            left = slot * (i + gap * 0.5f);
            right = slot * (i + 1 - gap * 0.5f);
        }

        /// <summary>The stride of the axis labels drawn: the last always, then every
        /// k-th before it, so that the centres of two drawn labels stand at least
        /// labelWidth apart (the drawing leaves out a label that its clamp at the
        /// right edge would bring nearer, AdminChart.DrawAxis).</summary>
        internal static int LabelStride(int n, double width, double labelWidth)
        {
            if (n <= 0 || width <= 0 || labelWidth <= 0) return 1;
            int fit = (int)Math.Floor(width / labelWidth);
            if (fit < 1) fit = 1;
            return Math.Max(1, (int)Math.Ceiling((double)n / fit));
        }

        /// <summary>Whether the label of index i is drawn under that stride.</summary>
        internal static bool LabelDrawn(int i, int n, int stride) { return n > 0 && i >= 0 && i < n && (n - 1 - i) % Math.Max(1, stride) == 0; }

        // ---- the words' boxes of a block (RULING-ADMIN-UI-LOOK1 F2) ---------------

        /// <summary>The geometry of a block's words, in px: each scale or axis word
        /// stands in a box LabelH high; the scale column is ScaleW wide and starts
        /// ScaleLeft left of the plot; an axis word is AxisW wide in a row AxisH high
        /// under the plot, and may reach AxisReach past the plot's right edge; two
        /// boxes keep LabelGap between them.</summary>
        internal const float LabelH = 16f, ScaleLeft = 44f, ScaleW = 38f, AxisH = 17f, AxisW = 64f, AxisReach = 4f, LabelGap = 2f;

        /// <summary>A scale word: the tick's value and the bottom of its box.</summary>
        internal struct ScaleWord
        {
            internal readonly int Value;
            internal readonly float Bottom;
            internal ScaleWord(int value, float bottom) { Value = value; Bottom = bottom; }
        }

        /// <summary>An axis word: the column's index and the left edge of its box.</summary>
        internal struct AxisWord
        {
            internal readonly int Index;
            internal readonly float Left;
            internal AxisWord(int index, float left) { Index = index; Left = left; }
        }

        /// <summary>A twin block's two plots in a plot of height h: the lower from 0
        /// to lowH, the upper from highY0 to h. The gap between them holds half a
        /// word and LabelGap, so each plot's words stand centred on their ticks.</summary>
        internal static void TwinParts(float h, out float lowH, out float highY0, out float highH)
        {
            float gap = Math.Max(LabelH / 2f + LabelGap, h * 0.08f);
            float part = Math.Max(0f, (h - gap) / 2f);
            lowH = part; highY0 = h - part; highH = part;
        }

        /// <summary>The scale words of one plot from y0 to y0 + h, from the lowest.
        /// The top tick's word is placed first (the scale's largest number is the
        /// one a reader needs), its box moved down to end at the plot's top; then
        /// the others from the bottom, each box centred on its tick. No box starts
        /// under floor or leaves its tick, none reaches over the plot's top (over
        /// LabelH / 2 for a plot whose top is lower), and two boxes keep LabelGap;
        /// a word that cannot be so placed is not written. With topAlone only the
        /// bottom and the top tick are written. A single plot's floor is
        /// -LabelH / 2; a twin's upper plot starts over its lower plot's words
        /// (FloorOver).</summary>
        internal static List<ScaleWord> ScaleWords(int max, float y0, float h, bool topAlone, float floor)
        {
            var o = new List<ScaleWord>();
            int top = NiceMax(max);
            int[] ticks = Ticks(max);
            float roof = Math.Max(y0 + h, LabelH / 2f);
            int last = ticks.Length - 1;
            float yTop = y0 + Fraction(ticks[last], top) * h;
            float topBottom = Math.Max(floor, Math.Min(yTop - LabelH / 2f, y0 + h - LabelH));
            bool topWritten = last > 0 && topBottom <= yTop + 0.01f && topBottom + LabelH <= roof + 0.01f;
            float ceiling = topWritten ? topBottom - LabelGap : roof;
            for (int i = 0; i < last; i++)
            {
                if (topAlone && i != 0) continue;
                float y = y0 + Fraction(ticks[i], top) * h;
                float bottom = Math.Max(floor, y - LabelH / 2f);
                if (bottom > y + 0.01f || bottom + LabelH > ceiling + 0.01f) continue;
                o.Add(new ScaleWord(ticks[i], bottom));
                floor = bottom + LabelH + LabelGap;
            }
            if (topWritten) o.Add(new ScaleWord(ticks[last], topBottom));
            return o;
        }

        /// <summary>The floor of the words of a plot drawn over a plot whose words'
        /// highest box ends at wordsTop (float.MinValue when it wrote none).</summary>
        internal static float FloorOver(float wordsTop)
        {
            return Math.Max(-LabelH / 2f, wordsTop + LabelGap);
        }

        /// <summary>The top of the highest box of these words; float.MinValue for none.</summary>
        internal static float WordsTop(List<ScaleWord> words)
        {
            float t = float.MinValue;
            if (words != null) foreach (var s in words) t = Math.Max(t, s.Bottom + LabelH);
            return t;
        }

        /// <summary>The axis words of n columns under a plot w wide, from the last
        /// back: the stride's words (LabelStride, LabelDrawn; a stride of whole
        /// strideUnits), each box AxisW wide and centred on its column, kept from 0
        /// to AxisReach past the right edge; a word whose box would come nearer than
        /// LabelGap to the next one written is left out.</summary>
        internal static List<AxisWord> AxisWords(int n, float w, int strideUnit)
        {
            var o = new List<AxisWord>();
            if (n <= 0 || w + AxisReach < AxisW) return o;   // a plot narrower than one word writes none
            int stride = LabelStride(n, w, AxisW);
            if (strideUnit > 1) stride = ((stride + strideUnit - 1) / strideUnit) * strideUnit;
            float next = float.MaxValue;
            for (int i = n - 1; i >= 0; i--)
            {
                if (!LabelDrawn(i, n, stride)) continue;
                float mid = (i + 0.5f) / n * w;
                float x = Math.Max(0f, Math.Min(mid - AxisW / 2f, w + AxisReach - AxisW));
                if (x + AxisW + LabelGap > next + 0.01f) continue;
                o.Add(new AxisWord(i, x));
                next = x;
            }
            return o;
        }

        // ---- palette ------------------------------------------------------

        internal struct Rgb
        {
            internal readonly float R, G, B;
            internal Rgb(float r, float g, float b) { R = r; G = g; B = b; }
        }

        /// <summary>The panel the drawings stand on (NativeUI's C_PANEL as it is
        /// seen over the page's background).</summary>
        internal static readonly Rgb Panel = new Rgb(0.10f, 0.11f, 0.14f);

        // The colours and what each means, the same in every drawing (ruling of
        // 24 Nov 2026): a ban red, a mute gold, a report (and a deleted message)
        // blue, a held or decided result orange, a reversal violet, the rest
        // grey; green is a mode and the searching players. A word or a legend
        // stands with every one of them. The harness measures the contrast of
        // each over the panel and the distances inside each drawing's set, as
        // the usual and the two common other colour visions see them.
        internal const int Blue = 0, Gold = 1, Violet = 2, Green = 3, Grey = 4, Red = 5, Orange = 6;

        internal static readonly Rgb[] Series =
        {
            new Rgb(0.392f, 0.710f, 1.000f),   // blue   #64B5FF
            new Rgb(1.000f, 0.851f, 0.302f),   // gold   #FFD94D
            new Rgb(0.588f, 0.510f, 1.000f),   // violet #9682FF
            new Rgb(0.435f, 0.839f, 0.435f),   // green  #6FD66F
            new Rgb(0.373f, 0.408f, 0.502f),   // grey   #5F6880
            new Rgb(1.000f, 0.439f, 0.439f),   // red    #FF7070
            new Rgb(0.941f, 0.627f, 0.188f),   // orange #F0A030
        };

        /// <summary>The colours of each drawing's series, in its own order (the
        /// games by mode; online and searching; new players and disconnects;
        /// the moderator groups; the bans of a month).</summary>
        internal static readonly int[] ModeColours = { Blue, Gold, Violet, Green, Grey };
        internal static readonly int[] HourColours = { Blue, Green };
        internal static readonly int[] NewColours = { Blue, Orange };
        internal static readonly int[] GroupColours = { Red, Gold, Blue, Orange, Violet, Grey };
        internal static readonly int[] MonthColours = { Red };

        private static double Linear(double c) { return c <= 0.04045 ? c / 12.92 : Math.Pow((c + 0.055) / 1.055, 2.4); }

        internal static double Luminance(Rgb c)
        {
            return 0.2126 * Linear(c.R) + 0.7152 * Linear(c.G) + 0.0722 * Linear(c.B);
        }

        /// <summary>The WCAG contrast of two colours, 1 to 21.</summary>
        internal static double Contrast(Rgb a, Rgb b)
        {
            double la = Luminance(a), lb = Luminance(b);
            return (Math.Max(la, lb) + 0.05) / (Math.Min(la, lb) + 0.05);
        }

        internal enum Vision { Usual, Protan, Deutan }

        /// <summary>A colour as the named colour vision sees it (Machado 2009 at
        /// full severity, in linear light), as linear R, G, B.</summary>
        internal static double[] Seen(Rgb c, Vision v)
        {
            double r = Linear(c.R), g = Linear(c.G), b = Linear(c.B);
            if (v == Vision.Protan)
                return new[] { 0.152286 * r + 1.052583 * g - 0.204868 * b, 0.114503 * r + 0.786281 * g + 0.099216 * b, -0.003882 * r - 0.048116 * g + 1.051998 * b };
            if (v == Vision.Deutan)
                return new[] { 0.367322 * r + 0.860646 * g - 0.227968 * b, 0.280085 * r + 0.672501 * g + 0.047413 * b, -0.011820 * r + 0.042940 * g + 0.968881 * b };
            return new[] { r, g, b };
        }

        private static double LabF(double t) { return t > 0.008856 ? Math.Pow(t, 1.0 / 3.0) : 7.787 * t + 16.0 / 116.0; }

        /// <summary>The distance of two colours in CIELAB (1976) as that vision
        /// sees them; under about 10 two small areas are hard to tell apart.</summary>
        internal static double Distance(Rgb a, Rgb b, Vision v)
        {
            double[] la = Lab(Seen(a, v)), lb = Lab(Seen(b, v));
            double d0 = la[0] - lb[0], d1 = la[1] - lb[1], d2 = la[2] - lb[2];
            return Math.Sqrt(d0 * d0 + d1 * d1 + d2 * d2);
        }

        private static double[] Lab(double[] c)
        {
            double r = Math.Max(0, Math.Min(1, c[0])), g = Math.Max(0, Math.Min(1, c[1])), b = Math.Max(0, Math.Min(1, c[2]));
            double x = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047;
            double y = 0.2126 * r + 0.7152 * g + 0.0722 * b;
            double z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883;
            double fx = LabF(x), fy = LabF(y), fz = LabF(z);
            return new[] { 116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz) };
        }
    }
}
