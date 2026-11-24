using System.Collections.Generic;
using UnityEngine;

namespace CompetitiveRounds
{
    /// <summary>Fold fix 1 (F5): stands on the root of every uGUI surface that owns
    /// the input (the uGUI terms of CompetitiveUI's input predicates) and says which
    /// surfaces are open, in the order they were enabled in. What that decides is
    /// InputSurfaceRules.Acts. A destroyed root leaves at its OnDisable, the end of
    /// the frame for Object.Destroy, so until then it stays where it stood.</summary>
    internal sealed class InputSurface : MonoBehaviour
    {
        private static readonly List<InputSurface> open = new List<InputSurface>();

        private void OnEnable() { InputSurfaceRules.Shown(open, this); }
        private void OnDisable() { InputSurfaceRules.Gone(open, this); }

        /// <summary>Per open surface, in their order: does the handler stand under its root.</summary>
        internal static bool[] Under(Transform handler)
        {
            var under = new bool[open.Count];
            for (int i = 0; i < under.Length; i++) under[i] = handler.IsChildOf(open[i].transform);
            return under;
        }

        /// <summary>The top surface's root, or null.</summary>
        internal static Transform TopRoot
        {
            get { var top = InputSurfaceRules.Top(open); return top != null ? top.transform : null; }
        }
    }
}
