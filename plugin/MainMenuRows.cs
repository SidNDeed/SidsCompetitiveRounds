using System;
using System.Reflection;
using UnityEngine;

namespace CompetitiveRounds
{
    /// <summary>The Unity half of MainMenuRowRules: it reads the game's main-menu
    /// rows into plain facts and asks the rules. Used by MainMenuInjector (the mod's
    /// own row) and by the avatar choices on the game's preset page
    /// (AvatarGridControls), which are cloned from the same QUIT row. TMP is reached
    /// through reflection only.</summary>
    internal static class MainMenuRows
    {
        private static Type tmpTextType;
        private static PropertyInfo tmpTextProp;

        internal static Type TmpTextType { get { return EnsureTmpText() ? tmpTextType : null; } }
        internal static PropertyInfo TmpTextProp { get { return EnsureTmpText() ? tmpTextProp : null; } }

        /// <summary>The game's QUIT row among the given rows (MainMenuRowRules.QuitRow
        /// decides; this gathers the facts): beside the anchor when there is one,
        /// anywhere when there is none. The labels are read, through reflection, only
        /// when no row's component decided.</summary>
        internal static ListMenuButton FindQuitRow(ListMenuButton[] all, ListMenuButton anchor)
        {
            if (all == null) return null;
            var rows = new MenuRow[all.Length];
            for (int i = 0; i < all.Length; i++) rows[i] = Facts(all[i], anchor);
            int at = MainMenuRowRules.QuitRow(rows);
            if (at < 0 && EnsureTmpText())
            {
                for (int i = 0; i < all.Length; i++)
                {
                    if (rows[i].SameParent) rows[i].Text = RowText(all[i]);
                }
                at = MainMenuRowRules.QuitRow(rows);
            }
            return at >= 0 ? all[at] : null;
        }

        private static MenuRow Facts(ListMenuButton b, ListMenuButton anchor)
        {
            var row = new MenuRow();
            try
            {
                if (b == null) return row;
                row.Name = b.gameObject.name;
                row.IsAnchor = anchor != null && ReferenceEquals(b, anchor);
                row.HasQuitButton = b.GetComponent<QuitButton>() != null;
                row.SameParent = anchor == null || b.transform.parent == anchor.transform.parent;   // last: an unreadable row is nobody's
            }
            catch { }
            return row;
        }

        private static string RowText(ListMenuButton b)
        {
            try
            {
                var tmp = b.GetComponentInChildren(tmpTextType, true);
                return tmp != null ? tmpTextProp.GetValue(tmp) as string : null;
            }
            catch { return null; }
        }

        private static bool EnsureTmpText()
        {
            if (tmpTextType != null && tmpTextProp != null) return true;
            try
            {
                foreach (var asm in AppDomain.CurrentDomain.GetAssemblies())
                {
                    tmpTextType = asm.GetType("TMPro.TMP_Text");
                    if (tmpTextType != null) break;
                }
                if (tmpTextType == null) return false;
                tmpTextProp = tmpTextType.GetProperty("text", BindingFlags.Public | BindingFlags.Instance);
                return tmpTextProp != null;
            }
            catch { return false; }
        }
    }
}
