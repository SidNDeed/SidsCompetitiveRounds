using System;
using System.Globalization;

namespace CompetitiveRounds
{
    /// <summary>The start of an FFA game, the decisions (report 483). No Unity,
    /// Photon or BepInEx type: tools/client-rules-harness runs them.</summary>
    internal static class FfaStartRules
    {
        // ------------------------------------------------------------ a load put aside

        /// <summary>The map load that waits for its count (FfaAssembly.CountHold).
        /// One load at most waits. A newer one that has to wait takes its place;
        /// a newer one that runs drops it. It never runs after a newer load:
        /// report 483 was the rematch prompt's load, put aside, run after the
        /// new game's own first load.</summary>
        internal sealed class CountHold
        {
            internal string Scene { get; private set; }
            private float _until;

            /// <summary>A load arrives. True: it runs now. False: it waits, and
            /// `replaced` names another load that waited until then.</summary>
            internal bool Arrive(string scene, bool countHere, float now, float waitS, out string replaced)
            {
                replaced = null;
                if (countHere) return true;
                if (Scene == scene)
                {
                    if (now < _until) return false;
                    Scene = null;
                    return true;
                }
                replaced = Scene;
                Scene = scene;
                _until = now + waitS;
                return false;
            }

            /// <summary>The waiting load, when its count is here or its wait is
            /// over; null otherwise. It no longer waits then.</summary>
            internal string Due(bool countHere, float now)
            {
                if (Scene == null || !countHere && now < _until) return null;
                return Drop();
            }

            /// <summary>A load ran, or the room was left: nothing waits any more.
            /// Returns what waited.</summary>
            internal string Drop()
            {
                string was = Scene;
                Scene = null;
                return was;
            }
        }

        // ------------------------------------------------------------ sitting a point out

        /// <summary>Whether LAG_OUT that began at a load still stands at a paired
        /// call-in: only while that load is the last one this client finished.
        /// A later load that had its count puts the client on a good map, so
        /// the state ends there, in the same game or in the next.</summary>
        internal static bool LagLoadStands(bool atLoad, int lagLoad, int lastLoad)
        {
            return atLoad && lagLoad == lastLoad;
        }
    }
}
