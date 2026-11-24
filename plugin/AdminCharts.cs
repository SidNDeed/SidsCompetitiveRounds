using System;
using System.Collections.Generic;
using System.Reflection;
using UnityEngine;

namespace CompetitiveRounds
{
    /// <summary>The few primitives every drawing of the admin pages is made of:
    /// a plain image and a text, placed from a panel's bottom left corner. No
    /// texture is made and nothing is painted per frame.</summary>
    internal static class AdminCharts
    {
        internal static readonly Color TEXT = new Color(0.86f, 0.88f, 0.93f), DIM = new Color(0.66f, 0.68f, 0.74f);
        internal static readonly Color PANEL = new Color(0.10f, 0.11f, 0.14f, 0.92f), GRID = new Color(1f, 1f, 1f, 0.07f);
        internal static readonly Color TRACK = new Color(1f, 1f, 1f, 0.06f), CURSOR = new Color(1f, 1f, 1f, 0.12f);

        internal static Color Of(int series)
        {
            var c = AdminChartRules.Series[((series % AdminChartRules.Series.Length) + AdminChartRules.Series.Length) % AdminChartRules.Series.Length];
            return new Color(c.R, c.G, c.B, 1f);
        }

        private static PropertyInfo rayProp;

        /// <summary>An image with no layout of its own and no hold on the pointer.</summary>
        internal static GameObject Image(Transform parent, string name)
        {
            var go = new GameObject(name);
            go.transform.SetParent(parent, false);
            go.AddComponent<RectTransform>();
            var img = go.AddComponent(UIFactory.tImage);
            try
            {
                if (rayProp == null) rayProp = UIFactory.tImage.GetProperty("raycastTarget", BindingFlags.Public | BindingFlags.Instance);
                rayProp?.SetValue(img, false);
            }
            catch { }
            return go;
        }

        /// <summary>Put an element at x, y from its parent's bottom left corner.</summary>
        internal static void Put(GameObject go, float x, float y, float w, float h)
        {
            var rt = go != null ? go.GetComponent<RectTransform>() : null;
            if (rt == null) return;
            rt.anchorMin = rt.anchorMax = Vector2.zero;
            rt.pivot = Vector2.zero;
            rt.localRotation = Quaternion.identity;
            rt.anchoredPosition = new Vector2(x, y);
            rt.sizeDelta = new Vector2(Mathf.Max(0f, w), Mathf.Max(0f, h));
        }

        /// <summary>A straight stroke from a to b, in the same coordinates.</summary>
        internal static void Stroke(GameObject go, Vector2 a, Vector2 b, float thick)
        {
            var rt = go != null ? go.GetComponent<RectTransform>() : null;
            if (rt == null) return;
            rt.anchorMin = rt.anchorMax = Vector2.zero;
            rt.pivot = new Vector2(0f, 0.5f);
            rt.anchoredPosition = a;
            rt.sizeDelta = new Vector2(Vector2.Distance(a, b), thick);
            rt.localRotation = Quaternion.Euler(0f, 0f, Mathf.Atan2(b.y - a.y, b.x - a.x) * Mathf.Rad2Deg);
        }

        /// <summary>Stretch an element over its parent, the given insets left free.</summary>
        internal static void Fill(GameObject go, float left, float bottom, float right, float top)
        {
            var rt = go != null ? go.GetComponent<RectTransform>() : null;
            if (rt == null) return;
            rt.anchorMin = Vector2.zero; rt.anchorMax = Vector2.one;
            rt.offsetMin = new Vector2(left, bottom); rt.offsetMax = new Vector2(-right, -top);
        }

        /// <summary>A strip at the top of its parent: `top` below the edge, `h` high.</summary>
        internal static void Top(GameObject go, float left, float right, float top, float h)
        {
            var rt = go != null ? go.GetComponent<RectTransform>() : null;
            if (rt == null) return;
            rt.anchorMin = new Vector2(0f, 1f); rt.anchorMax = new Vector2(1f, 1f);
            rt.pivot = new Vector2(0.5f, 1f);
            rt.offsetMin = new Vector2(left, -top - h); rt.offsetMax = new Vector2(-right, -top);
        }

        internal static GameObject Go(object text) { var c = text as Component; return c != null ? c.gameObject : null; }

        /// <summary>One line of text with no layout of its own; its words are set
        /// raw (they are translated where they are made).</summary>
        internal static object Text(Transform parent, string name, float pt, Color colour, int align, bool bold)
        {
            var t = UIFactory.CreateText(name, parent, "", pt, colour, align, sizeDelta: Vector2.zero);
            UIFactory.FitOneLine(t);
            if (bold) UIFactory.SetBold(t, true);
            return t;
        }
    }

    /// <summary>One block of the Overview: a title, a unit, the value in words
    /// (the last one, or the column's under the pointer), a legend, and a plot
    /// of columns, stacked columns, two rows of columns, or lines with gaps. A
    /// plot is rebuilt when its data or its size changes, never per frame.</summary>
    internal sealed class AdminChart
    {
        private enum Kind { None, Stacked, Twin, Lines }

        internal readonly GameObject Root;
        private readonly object title, unit, readout, none, note;
        private readonly GameObject legend, plot, cursor;
        private readonly RectTransform plotRT;
        private readonly List<GameObject> images = new List<GameObject>();
        private readonly List<object> labels = new List<object>();
        private readonly List<GameObject> keyBoxes = new List<GameObject>();
        private readonly List<object> keyTexts = new List<object>();
        private int usedImages, usedLabels;

        private const float Left = AdminChartRules.ScaleLeft, AxisH = AdminChartRules.AxisH, TitleH = 20f, ReadH = 18f, KeyH = 17f, Pad = 6f;

        private object key;
        private bool stale;
        private Kind kind;
        private string[] axis, words;
        private int?[][] series;
        private int[] colours;
        private int strideUnit = 1;
        private string rest = "", noteWords = "";
        private Func<int, string> say;
        private float drawnW = -1f, drawnH = -1f;
        private int under = -1;

        internal AdminChart(string name, Transform parent, bool withLegend, float minH, float flexH)
        {
            Root = UIFactory.CreatePanel(name, parent, AdminCharts.PANEL);
            UIFactory.AddLE(Root, minH: minH, flexH: flexH, flexW: 1);
            title = AdminCharts.Text(Root.transform, name + "T", AdminPageRules.TitlePt, AdminCharts.TEXT, UIFactory.AlignMidLeft, true);
            AdminCharts.Top(AdminCharts.Go(title), Pad + 2, Pad, 4f, TitleH);
            unit = AdminCharts.Text(Root.transform, name + "U", AdminPageRules.TextPt, AdminCharts.DIM, UIFactory.AlignMidRight, false);
            AdminCharts.Top(AdminCharts.Go(unit), Pad, Pad + 2, 4f, TitleH);
            readout = AdminCharts.Text(Root.transform, name + "R", AdminPageRules.ValuePt, AdminCharts.TEXT, UIFactory.AlignMidLeft, false);
            AdminCharts.Top(AdminCharts.Go(readout), Pad + 2, Pad, 4f + TitleH, ReadH);
            legend = new GameObject(name + "K"); legend.transform.SetParent(Root.transform, false); legend.AddComponent<RectTransform>();
            AdminCharts.Top(legend, Pad + 2, Pad, 4f + TitleH + ReadH, KeyH);
            note = AdminCharts.Text(legend.transform, name + "KN", AdminPageRules.TextPt, AdminCharts.DIM, UIFactory.AlignMidRight, false);
            AdminCharts.Top(AdminCharts.Go(note), 0f, 0f, 0f, KeyH);
            legend.SetActive(withLegend);
            plot = new GameObject(name + "P"); plot.transform.SetParent(Root.transform, false);
            plotRT = plot.AddComponent<RectTransform>();
            AdminCharts.Fill(plot, Pad + Left, Pad + AxisH, Pad + 4f, 6f + TitleH + ReadH + (withLegend ? KeyH : 0f) + 4f);
            cursor = AdminCharts.Image(plot.transform, name + "C");
            UIFactory.SetImageColor(cursor, AdminCharts.CURSOR);
            cursor.SetActive(false);
            none = AdminCharts.Text(Root.transform, name + "N", AdminPageRules.ValuePt, AdminCharts.DIM, UIFactory.AlignMidCenter, false);
            AdminCharts.Fill(AdminCharts.Go(none), Pad, Pad, Pad, TitleH);
        }

        internal void Head(string titleWords, string unitWords)
        {
            UIFactory.SetTextRaw(title, titleWords);
            UIFactory.SetTextRaw(unit, unitWords);
        }

        /// <summary>One sentence at the right of the legend, drawn with the next data.</summary>
        internal void Note(string sentence) { noteWords = sentence ?? ""; }

        /// <summary>The words that stand in the block's place.</summary>
        internal void SayNone(object dataKey, string words)
        {
            if (key != null && key.Equals(dataKey) && kind == Kind.None) return;
            key = dataKey; kind = Kind.None; stale = true; rest = "";
            series = null; axis = null; this.words = null; say = null;
            UIFactory.SetTextRaw(none, words);
            Draw();
        }

        internal void Stacked(object dataKey, string[] axisWords, string[] seriesWords, int[] seriesColours, int?[][] data, string restWords, Func<int, string> sayColumn)
        {
            Take(dataKey, Kind.Stacked, axisWords, seriesWords, seriesColours, data, 1, restWords, sayColumn);
        }

        internal void Twin(object dataKey, string[] axisWords, string[] seriesWords, int[] seriesColours, int?[][] data, string restWords, Func<int, string> sayColumn)
        {
            Take(dataKey, Kind.Twin, axisWords, seriesWords, seriesColours, data, 1, restWords, sayColumn);
        }

        internal void Lines(object dataKey, string[] axisWords, string[] seriesWords, int[] seriesColours, int?[][] data, int labelEvery, string restWords, Func<int, string> sayColumn)
        {
            Take(dataKey, Kind.Lines, axisWords, seriesWords, seriesColours, data, labelEvery, restWords, sayColumn);
        }

        private void Take(object dataKey, Kind k, string[] axisWords, string[] seriesWords, int[] seriesColours, int?[][] data, int labelEvery, string restWords, Func<int, string> sayColumn)
        {
            if (key != null && key.Equals(dataKey) && kind == k) return;
            key = dataKey; kind = k; stale = true;
            axis = axisWords; words = seriesWords; colours = seriesColours; series = data; strideUnit = Math.Max(1, labelEvery);
            rest = restWords ?? ""; say = sayColumn; under = -1;
            Draw();
        }

        // ---- drawing ---------------------------------------------------------

        private GameObject NextImage(Color c)
        {
            if (usedImages >= images.Count) images.Add(AdminCharts.Image(plot.transform, "i"));
            var go = images[usedImages++];
            if (!go.activeSelf) go.SetActive(true);
            UIFactory.SetImageColor(go, c);
            return go;
        }

        private void NextLabel(string text, float x, float y, float w, float h, int align)
        {
            if (usedLabels >= labels.Count) labels.Add(AdminCharts.Text(plot.transform, "l", AdminPageRules.TextPt, AdminCharts.DIM, UIFactory.AlignMidRight, false));
            var t = labels[usedLabels++];
            var go = AdminCharts.Go(t);
            if (go != null && !go.activeSelf) go.SetActive(true);
            UIFactory.SetAlign(t, align);
            UIFactory.SetTextRaw(t, text);
            AdminCharts.Put(go, x, y, w, h);
        }

        private void Draw()
        {
            float w = plotRT.rect.width, h = plotRT.rect.height;
            if (w < 8f || h < 8f) return;   // the layout has not run yet; Tick draws
            stale = false; drawnW = w; drawnH = h;
            usedImages = 0; usedLabels = 0;
            cursor.SetActive(false); under = -1;
            var noneGO = AdminCharts.Go(none);
            if (noneGO != null) noneGO.SetActive(kind == Kind.None);
            UIFactory.SetTextRaw(readout, rest);
            DrawKeys();
            if (kind != Kind.None && series != null && axis != null && axis.Length > 0)
            {
                if (kind == Kind.Twin)
                {
                    // F2: the plots and their words where the rules put them; the upper's words start over the lower's.
                    float lowH, highY0, highH;
                    AdminChartRules.TwinParts(h, out lowH, out highY0, out highH);
                    float lowTop = DrawColumns(1, 1, 0f, lowH, w, -AdminChartRules.LabelH / 2f);
                    DrawColumns(0, 1, highY0, highH, w, AdminChartRules.FloorOver(lowTop));
                }
                else if (kind == Kind.Stacked) DrawColumns(0, series.Length, 0f, h, w, -AdminChartRules.LabelH / 2f);
                else DrawLines(w, h);
                DrawAxis(w);
            }
            for (int i = usedImages; i < images.Count; i++) if (images[i].activeSelf) images[i].SetActive(false);
            for (int i = usedLabels; i < labels.Count; i++) { var go = AdminCharts.Go(labels[i]); if (go != null && go.activeSelf) go.SetActive(false); }
        }

        private void DrawKeys()
        {
            int n = kind == Kind.None || words == null ? 0 : words.Length;
            UIFactory.SetTextRaw(note, n > 0 ? noteWords : "");
            float x = 0f;
            for (int i = 0; i < n; i++)
            {
                if (i >= keyBoxes.Count)
                {
                    keyBoxes.Add(AdminCharts.Image(legend.transform, "kb"));
                    keyTexts.Add(AdminCharts.Text(legend.transform, "kt", AdminPageRules.TextPt, AdminCharts.TEXT, UIFactory.AlignMidLeft, false));
                }
                var box = keyBoxes[i]; var go = AdminCharts.Go(keyTexts[i]);
                box.SetActive(true); if (go != null) go.SetActive(true);
                UIFactory.SetImageColor(box, AdminCharts.Of(colours[i]));
                UIFactory.SetTextRaw(keyTexts[i], words[i]);
                float tw = Mathf.Max(UIFactory.MeasureTextWidth(keyTexts[i], words[i]), (float)AdminMenuRules.TextWidth(words[i], AdminPageRules.TextPt));
                AdminCharts.Put(box, x, 3f, 11f, 11f);
                AdminCharts.Put(go, x + 16f, 0f, tw + 4f, KeyH);
                x += 16f + tw + 18f;
            }
            for (int i = n; i < keyBoxes.Count; i++) { keyBoxes[i].SetActive(false); var go = AdminCharts.Go(keyTexts[i]); if (go != null) go.SetActive(false); }
        }

        /// <summary>The grid lines and the scale words of one plot (F2: the words as
        /// AdminChartRules.ScaleWords places them); returns the top of its highest word.</summary>
        private float DrawScale(int max, float y0, float h, float w, bool topAlone, float floor)
        {
            int top = AdminChartRules.NiceMax(max);
            int[] ticks = AdminChartRules.Ticks(max);
            for (int i = 0; i < ticks.Length; i++)
            {
                if (topAlone && i != 0 && i != ticks.Length - 1) continue;
                AdminCharts.Put(NextImage(AdminCharts.GRID), 0f, y0 + AdminChartRules.Fraction(ticks[i], top) * h, w, 1f);
            }
            var words = AdminChartRules.ScaleWords(max, y0, h, topAlone, floor);
            foreach (var s in words)
                NextLabel(AdminPageRules.N(s.Value), -Left, s.Bottom, AdminChartRules.ScaleW, AdminChartRules.LabelH, UIFactory.AlignMidRight);
            return AdminChartRules.WordsTop(words);
        }

        private float DrawColumns(int from, int count, float y0, float h, float w, float floor)
        {
            var part = new int?[count][];
            for (int s = 0; s < count; s++) part[s] = series[from + s];
            int max = AdminChartRules.MaxTotal(part, axis.Length);
            int top = AdminChartRules.NiceMax(max);
            float wordsTop = DrawScale(max, y0, h, w, kind == Kind.Twin, floor);
            for (int i = 0; i < axis.Length; i++)
            {
                float l, r; float[] lo, hi;
                AdminChartRules.ColumnSpan(i, axis.Length, 0.28f, out l, out r);
                AdminChartRules.StackAt(part, i, top, out lo, out hi);
                for (int s = 0; s < count; s++)
                {
                    if (hi[s] <= lo[s]) continue;
                    AdminCharts.Put(NextImage(AdminCharts.Of(colours[from + s])), l * w, y0 + lo[s] * h, (r - l) * w, Mathf.Max(1f, (hi[s] - lo[s]) * h));
                }
            }
            return wordsTop;
        }

        private void DrawLines(float w, float h)
        {
            int max = AdminChartRules.Max(series);
            int top = AdminChartRules.NiceMax(max);
            DrawScale(max, 0f, h, w, false, -AdminChartRules.LabelH / 2f);
            int n = axis.Length;
            for (int s = 0; s < series.Length; s++)
            {
                var c = AdminCharts.Of(colours[s]);
                var runs = AdminChartRules.Runs(series[s]);
                for (int r = 0; r < runs.Count; r++)
                {
                    int a = runs[r][0], b = runs[r][1];
                    if (a == b) { var p = At(s, a, n, w, h, top); AdminCharts.Put(NextImage(c), p.x - 1.5f, p.y - 1.5f, 3f, 3f); continue; }
                    for (int i = a; i < b; i++) AdminCharts.Stroke(NextImage(c), At(s, i, n, w, h, top), At(s, i + 1, n, w, h, top), s == 0 ? 2.2f : 1.6f);
                }
            }
        }

        private Vector2 At(int s, int i, int n, float w, float h, int top)
        {
            return new Vector2((i + 0.5f) / n * w, AdminChartRules.Fraction(series[s][i] ?? 0, top) * h);
        }

        private void DrawAxis(float w)
        {
            // F2: the words as AdminChartRules.AxisWords places them: kept between the plot's
            // left edge and 4 px past its right, and two boxes never meet.
            foreach (var a in AdminChartRules.AxisWords(axis.Length, w, strideUnit))
                NextLabel(axis[a.Index], a.Left, -AxisH, AdminChartRules.AxisW, AdminChartRules.LabelH, UIFactory.AlignMidCenter);
        }

        // ---- the pointer ------------------------------------------------------------

        private static readonly Vector3[] corners = new Vector3[4];

        /// <summary>Called once a frame while the page is open: draws when the
        /// size changed or data waits, and shows the column under the pointer.</summary>
        internal void Tick(Vector3 mouse, bool pointer)
        {
            if (Root == null || !Root.activeInHierarchy) return;
            float w = plotRT.rect.width, h = plotRT.rect.height;
            if (stale || Mathf.Abs(w - drawnW) > 0.5f || Mathf.Abs(h - drawnH) > 0.5f) Draw();
            int at = -1;
            if (pointer && kind != Kind.None && axis != null && say != null)
            {
                plotRT.GetWorldCorners(corners);
                if (mouse.y >= corners[0].y && mouse.y < corners[2].y)
                    at = AdminChartRules.ColumnAt(mouse.x - corners[0].x, corners[2].x - corners[0].x, axis.Length);
            }
            if (at == under) return;
            under = at;
            if (at < 0) { cursor.SetActive(false); UIFactory.SetTextRaw(readout, rest); return; }
            float l, r;
            AdminChartRules.ColumnSpan(at, axis.Length, 0f, out l, out r);
            AdminCharts.Put(cursor, l * w, 0f, (r - l) * w, h);
            cursor.SetActive(true);
            UIFactory.SetTextRaw(readout, say(at));
        }
    }

    /// <summary>Horizontal bars in a list: a label, a bar and its value in words.
    /// The rows are pooled; a row can be pressed when its caller wires it.</summary>
    internal sealed class AdminBars
    {
        internal struct Row { internal string Label, Value; internal int? Amount; internal int Series; internal bool Strong; }

        internal readonly GameObject Root;
        private readonly Transform rowsParent;
        private readonly object title, unit, readout, none;
        private readonly List<GameObject> rows = new List<GameObject>();
        private readonly List<object> labels = new List<object>(), values = new List<object>();
        private readonly List<GameObject> fills = new List<GameObject>();
        private readonly float labelW, valueW, rowH;
        private const float HeadH = 42f;
        private object key;

        internal int Count { get; private set; }
        internal GameObject RowAt(int i) { return i >= 0 && i < rows.Count ? rows[i] : null; }

        /// <summary>`rowsIn` null puts the rows into the block itself; a scroll
        /// view's content puts them there.</summary>
        internal AdminBars(string name, Transform parent, float labelWidth, float valueWidth, float rowHeight, float minH, float flexH, bool scroll)
        {
            labelW = labelWidth; valueW = valueWidth; rowH = rowHeight;
            Root = UIFactory.CreatePanel(name, parent, AdminCharts.PANEL);
            UIFactory.AddLE(Root, minH: minH, flexH: flexH, flexW: 1);
            title = AdminCharts.Text(Root.transform, name + "T", AdminPageRules.TitlePt, AdminCharts.TEXT, UIFactory.AlignMidLeft, true);
            AdminCharts.Top(AdminCharts.Go(title), 8f, 6f, 4f, 20f);
            unit = AdminCharts.Text(Root.transform, name + "U", AdminPageRules.TextPt, AdminCharts.DIM, UIFactory.AlignMidRight, false);
            AdminCharts.Top(AdminCharts.Go(unit), 6f, 8f, 4f, 20f);
            readout = AdminCharts.Text(Root.transform, name + "R", AdminPageRules.ValuePt, AdminCharts.TEXT, UIFactory.AlignMidLeft, false);
            AdminCharts.Top(AdminCharts.Go(readout), 8f, 6f, 24f, 18f);
            none = AdminCharts.Text(Root.transform, name + "N", AdminPageRules.ValuePt, AdminCharts.DIM, UIFactory.AlignMidCenter, false);
            AdminCharts.Fill(AdminCharts.Go(none), 6f, 6f, 6f, 20f);
            if (scroll)
            {
                var sv = UIFactory.CreateScrollView(name + "SV", Root.transform, spacing: 2);
                AdminCharts.Fill(sv.scrollGO, 8f, 6f, 6f, HeadH);
                rowsParent = sv.content.transform;
            }
            else
            {
                var box = new GameObject(name + "B"); box.transform.SetParent(Root.transform, false); box.AddComponent<RectTransform>();
                AdminCharts.Fill(box, 8f, 5f, 8f, HeadH);
                UIFactory.AddVLG(box, spacing: 1);
                rowsParent = box.transform;
            }
        }

        internal void Head(string titleWords, string unitWords, string valueWords)
        {
            UIFactory.SetTextRaw(title, titleWords);
            UIFactory.SetTextRaw(unit, unitWords);
            UIFactory.SetTextRaw(readout, valueWords);
        }

        internal void SayNone(object dataKey, string words)
        {
            key = dataKey; Count = 0;
            UIFactory.SetTextRaw(none, words);
            var go = AdminCharts.Go(none); if (go != null) go.SetActive(true);
            for (int i = 0; i < rows.Count; i++) if (rows[i].activeSelf) rows[i].SetActive(false);
        }

        /// <summary>True when the rows were painted anew (the caller wires them then).</summary>
        internal bool Set(object dataKey, IList<Row> data)
        {
            if (key != null && key.Equals(dataKey) && Count == data.Count) return false;
            key = dataKey; Count = data.Count;
            var noneGO = AdminCharts.Go(none); if (noneGO != null) noneGO.SetActive(false);
            int max = 0;
            for (int i = 0; i < data.Count; i++) if (data[i].Amount.HasValue && data[i].Amount.Value > max) max = data[i].Amount.Value;
            for (int i = 0; i < data.Count; i++)
            {
                if (i >= rows.Count) NewRow();
                rows[i].SetActive(true);
                UIFactory.SetTextRaw(labels[i], UIFactory.FitToWidth(labels[i], data[i].Label, labelW - 4f));
                UIFactory.SetColor(labels[i], data[i].Strong ? Color.white : AdminCharts.TEXT);
                UIFactory.SetTextRaw(values[i], data[i].Value);
                var rt = fills[i].GetComponent<RectTransform>();
                rt.anchorMin = Vector2.zero;
                rt.anchorMax = new Vector2(data[i].Amount.HasValue && max > 0 ? Mathf.Clamp01((float)data[i].Amount.Value / max) : 0f, 1f);
                rt.offsetMin = Vector2.zero; rt.offsetMax = Vector2.zero;
                UIFactory.SetImageColor(fills[i], AdminCharts.Of(data[i].Series));
            }
            for (int i = data.Count; i < rows.Count; i++) if (rows[i].activeSelf) rows[i].SetActive(false);
            return true;
        }

        private void NewRow()
        {
            int i = rows.Count;
            var row = UIFactory.CreateButton("br" + i, rowsParent, "", 12f, AdminCharts.TEXT, new Color(1f, 1f, 1f, 0.03f), null, sizeDelta: new Vector2(100, rowH));
            UIFactory.AddHLG(row, spacing: 0, padL: 4, padR: 4);
            UIFactory.SetFlexW(row, 1f);
            UIFactory.SetMinH(row, rowH);
            var own = UIFactory.GetButtonText(row); var ownGO = AdminCharts.Go(own);
            if (ownGO != null) ownGO.SetActive(false);   // the button's own label has no part in the row
            var label = UIFactory.CreateText("brl" + i, row.transform, "", AdminPageRules.TextPt, AdminCharts.TEXT, UIFactory.AlignMidLeft, sizeDelta: new Vector2(labelW, rowH));
            UIFactory.FitOneLine(label);
            var track = AdminCharts.Image(row.transform, "brt" + i);
            UIFactory.SetImageColor(track, AdminCharts.TRACK);
            UIFactory.AddLE(track, minW: 20, flexW: 1);
            var fill = AdminCharts.Image(track.transform, "brf" + i);
            var value = UIFactory.CreateText("brv" + i, row.transform, "", AdminPageRules.TextPt, AdminCharts.TEXT, UIFactory.AlignMidRight, sizeDelta: new Vector2(valueW, rowH));
            UIFactory.FitOneLine(value);
            rows.Add(row); labels.Add(label); values.Add(value); fills.Add(fill);
        }
    }

    /// <summary>One frame of the open admin panel: the drawings' pointer, the
    /// Overview's minute, the Log's search and hover. It stands on the panel, so
    /// it runs only while that panel is shown.</summary>
    internal sealed class AdminTicker : MonoBehaviour
    {
        private void Update()
        {
            try { NativeUI.AdminTick(); }
            catch (System.Exception ex) { NativeUI.AdminTickFailed(ex); }
        }
    }
}
