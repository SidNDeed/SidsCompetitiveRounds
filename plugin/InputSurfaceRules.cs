using System.Collections.Generic;

namespace CompetitiveRounds
{
    /// <summary>Fold fix 1 (F5): which click handlers act while a surface owns
    /// the input (ClickHandler.ModalBlockInput). Unity-free, executed by the
    /// client rules harness as suite "inputsurface". A surface that owns the
    /// input carries an InputSurface on its root; the open ones stand in the
    /// order they were shown in, and the last is the top one.
    ///
    /// One rule for the press, the release and the Submit (ClickHandler.
    /// ModalAllows). Nothing inside a surface's root needs bypassModalBlock any
    /// more: the marks that stand there (MarkPopupChildrenInteractive, the single
    /// flags, UIFactory.ActUnderModalBlock) change nothing while their root is the
    /// top one and give nothing while it is not. The mark decides only outside
    /// every root, where the header strip's icons carry it.</summary>
    internal static class InputSurfaceRules
    {
        /// <summary>blocked: a surface owns the input. suspended: a modal with no
        /// backdrop of its own is up, over every surface. under[i]: the handler
        /// stands under the i-th open surface's root, the last being the top one.
        /// marked: it carries bypassModalBlock.</summary>
        internal static bool Acts(bool blocked, bool suspended, bool[] under, bool marked)
        {
            if (!blocked) return true;
            if (suspended) return false;
            bool inside = false;
            for (int i = 0; i < under.Length; i++) inside |= under[i];
            return inside ? under[under.Length - 1] : marked;
        }

        /// <summary>A surface was shown: it is the top one, once.</summary>
        internal static void Shown<T>(List<T> open, T surface) where T : class
        {
            open.Remove(surface);
            open.Add(surface);
        }

        /// <summary>A surface is gone: the one shown before it is the top again.</summary>
        internal static void Gone<T>(List<T> open, T surface) where T : class { open.Remove(surface); }

        internal static T Top<T>(List<T> open) where T : class { return open.Count > 0 ? open[open.Count - 1] : null; }
    }
}
