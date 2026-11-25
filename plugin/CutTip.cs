using System;
using System.Collections.Generic;
using UnityEngine;

namespace CompetitiveRounds
{
    /// <summary>UI pass 1 (U4): a name or a title that its cell cuts shows whole
    /// while the mouse is over the cell. The surfaces say what a cell stands for
    /// when they fill it (Note); a cell that shows all of it is not kept. One
    /// click-through line over the page; asked once per open frame, and only a
    /// handful of cells are ever cut.</summary>
    internal static class CutTip
    {
        private sealed class Cell { internal Component tmp; internal string whole; }

        private const float H = 28f, PAD = 10f;
        private static readonly Dictionary<object, Cell> cells = new Dictionary<object, Cell>();
        private static readonly List<object> dead = new List<object>();
        private static TmpOverlayPanel panel;
        private static object line;
        private static object shownFor;
        private static string shownText;   // F8: the text the line says, for shownFor

        /// <summary>What a cell stands for, said at every fill with the text that was
        /// written into it.</summary>
        internal static void Note(object tmp, string shownRich, string name, string title)
        {
            var comp = tmp as Component;
            if (comp == null) return;
            if (!BoardTextRules.Lost(GameStateWatcher.StripRichText(shownRich ?? ""), name, title))
            {
                cells.Remove(tmp);
                // F8 (CLIENT-FOLD-4-FIX1): the hovered cell now shows all of its text: the line goes at once
                if (ReferenceEquals(shownFor, tmp)) Hide();
                return;
            }
            Cell c;
            if (!cells.TryGetValue(tmp, out c))
                cells[tmp] = c = new Cell { tmp = comp };
            c.whole = name + (string.IsNullOrEmpty(title) ? "" : " [" + title + "]");
            // F8: the hovered cell was filled with another text: the line says the new one at once
            if (ReferenceEquals(shownFor, tmp) && line != null && OverlayRules.TipRewrite(true, panel != null && panel.Visible, shownText, c.whole))
                Say(c.whole);
        }

        private static void Say(string whole)
        {
            shownText = whole;
            UIFactory.SetTextRaw(line, "<b>" + whole.Replace("<", "(").Replace(">", ")") + "</b>");
        }

        internal static void Tick()
        {
            if (cells.Count == 0 || ProfileCard.IsOpen) { Hide(); return; }
            Vector2 mouse = Input.mousePosition;
            foreach (var kv in cells)
            {
                var c = kv.Value;
                if (c.tmp == null) { dead.Add(kv.Key); continue; }
                if (!NativeUI.PointerOverActive(c.tmp.gameObject) || Masked(c.tmp.transform)) continue;
                // F9 (CLIENT-FOLD-4-FIX1, lesson 1337): only a cell of the surface that owns the pointer, by the click gate's own rule
                if (!ClickHandler.SurfaceOwns(c.tmp.transform)) continue;
                Show(kv.Key, c, mouse);
                Forget();
                return;
            }
            Forget();
            Hide();
        }

        private static void Forget()
        {
            for (int i = 0; i < dead.Count; i++) cells.Remove(dead[i]);
            dead.Clear();
        }

        /// <summary>The mouse stands outside a scroll list's window the cell is in.</summary>
        private static bool Masked(Transform t)
        {
            for (var p = t.parent; p != null; p = p.parent)
                if (p.gameObject.name == "Viewport" && !NativeUI.PointerOverActive(p.gameObject)) return true;
            return false;
        }

        private static void Show(object key, Cell c, Vector2 mouse)
        {
            if (panel == null) panel = new TmpOverlayPanel("CR_CutTip");
            bool rebuilt;
            if (!panel.Ensure(out rebuilt)) return;
            if (rebuilt || line == null)
            {
                panel.SetBackdrop(new Color(0.06f, 0.07f, 0.10f, PageBackdropRules.Opaque));
                line = panel.AddText("Line", PAD, 0f, 1200f, H, 16f, Color.white, UIFactory.AlignMidLeft);
                UIFactory.SetOverflowMode(line, 0);
                shownFor = null;
                shownText = null;
            }
            if (OverlayRules.TipRewrite(ReferenceEquals(shownFor, key), panel.Visible, shownText, c.whole))
            {
                shownFor = key;
                Say(c.whole);
            }
            float w = UIFactory.MeasureTextWidth(line, c.whole);
            w = (w > 0f ? w : c.whole.Length * 10f) + 2f * PAD + 4f;
            float x = Mathf.Max(4f, Mathf.Min(mouse.x + 14f, Screen.width - w - 4f));
            float y = Mathf.Max(4f, Mathf.Min(mouse.y + 16f, Screen.height - H - 4f));
            panel.SetRect(x, y, w, H);
            panel.Show();
        }

        internal static void Hide()
        {
            shownFor = null;
            shownText = null;
            if (panel != null && panel.Visible) panel.Hide();
        }
    }
}
