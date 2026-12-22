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

        // ------------------------------------------------------------ the presence beat and the receipts

        /// <summary>The server refuses (429) a census less than 5 s after the last
        /// one it took (ASM_PRESENCE_PERIOD_S). The client counts from its own
        /// last send, so the beat keeps half a second over that; a census counts
        /// as fresh for 6 s, so it is no longer than this.</summary>
        internal const float BeatS = 5.5f;
        internal const float AgainS = 1f;
        internal const float LongestWaitS = 30f;

        /// <summary>The wait after a census post: the beat; after a first refusal
        /// the answer's own wait, or a second; after a further one at least the
        /// beat, so a seat that is refused for good does not post faster.</summary>
        internal static float CensusWaitS(int refusedInRow, int retryAfterS)
        {
            float asked = retryAfterS > 0 ? Math.Min(LongestWaitS, retryAfterS) : 0f;
            if (refusedInRow <= 0) return BeatS;
            return refusedInRow == 1 ? Math.Max(AgainS, asked) : Math.Max(BeatS, asked);
        }

        /// <summary>Whether a receipt's failed answer ends its tries: any 4xx but
        /// 429, which says "later".</summary>
        internal static bool ReceiptFinal(int code)
        {
            return code >= 400 && code < 500 && code != 429;
        }

        /// <summary>The wait before a receipt's next try.</summary>
        internal static float ReceiptWaitS(int code, int retryAfterS)
        {
            return code == 429 && retryAfterS > 0 ? Math.Min(LongestWaitS, retryAfterS) : AgainS;
        }

        /// <summary>The Retry-After line at the end of a failed answer's text
        /// (ApiClient's error form), in whole seconds; 0 without one.</summary>
        internal static int RetryAfterS(string answer)
        {
            if (string.IsNullOrEmpty(answer)) return 0;
            const string Mark = "\nRetry-After:";
            int i = answer.LastIndexOf(Mark, StringComparison.Ordinal);
            int n;
            return i >= 0 && int.TryParse(answer.Substring(i + Mark.Length).Trim(), NumberStyles.Integer,
                                          CultureInfo.InvariantCulture, out n) && n > 0 ? n : 0;
        }
    }
}
