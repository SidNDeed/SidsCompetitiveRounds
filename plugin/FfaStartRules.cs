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
            private float _until, _waitS;
            private int _game, _k;
            private bool _over;   // the point the waiting load arrived in is over

            /// <summary>The point this client is at, told before each Arrive and
            /// Due. When it moves on within a game, the count that comes next is
            /// for the next load, not for the one that waits: that one waits its
            /// time once more, and the next load drops it. A new game changes
            /// nothing: its first load can be here before this client starts it,
            /// and then the count is that load's own.</summary>
            internal void At(int game, int k, float now)
            {
                bool moved = game == _game && k != _k;
                _game = game;
                _k = k;
                if (!moved || Scene == null) return;
                _over = true;
                _until = now + _waitS;
            }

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
                _over = false;
                _waitS = waitS;
                _until = now + waitS;
                return false;
            }

            /// <summary>The waiting load, when its wait is over; null otherwise.
            /// It no longer waits then. Its count ends the wait SettleS later:
            /// the host sends a count just before the load it is for, so a newer
            /// load can be right behind it, and that one drops this one.</summary>
            internal string Due(bool countHere, float now)
            {
                if (Scene == null) return null;
                if (_over) countHere = false;
                if (countHere && now + SettleS < _until) _until = now + SettleS;
                return now < _until ? null : Drop();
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

        internal const float SettleS = 0.25f;

        /// <summary>A load that finds no count of its own: the count that the load
        /// before it used serves it too when that one was for the same point (the
        /// rematch prompt's load took the new game's count) and no newer count
        /// is here.</summary>
        internal static bool UsedCountServes(bool newerHere, int usedGame, int usedK, int game, int k)
        {
            return !newerHere && usedGame == game && usedK == k;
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

        /// <summary>LAG_OUT ended at the call-in of the very point that cr_lag
        /// names: the game that cr_lag names from then on, with point 0. The game
        /// itself, so its reporter election still skips this seat; at point 0 -1,
        /// because (game, 0) is what the others read as sitting out there. No
        /// seat's game is -1; 0 is a late joiner's until its first snapshot.
        /// FfaLateEntry.OnNextRound names the game again.</summary>
        internal static int LagGameSaid(int game, int k)
        {
            return k == 0 ? -1 : game;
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

        /// <summary>Whether a call-in posts its own census now. Where this seat's
        /// beat runs for the whole sitting (a granted seat of a readmission
        /// lobby) only when the beat is due: the server refuses an earlier one,
        /// and each refusal moves the next beat. Elsewhere always.</summary>
        internal static bool CallInSends(bool beatRuns, bool due)
        {
            return !beatRuns || due;
        }

        /// <summary>A post sent this long ago (two seconds over its own timeout)
        /// is not on its way any more, answered or not.</summary>
        internal const float LostS = 6f;

        /// <summary>Whether the post behind `flag`, sent `sinceS` ago, still keeps
        /// the next one back. Its callback clears the flag; a coroutine that ends
        /// before it (a scene change destroys the mod's host) never calls it.</summary>
        internal static bool InFlight(bool flag, float sinceS)
        {
            return flag && sinceS < LostS;
        }

        /// <summary>Whether a loop that `loopHost` started still runs: only on the
        /// host of now. A destroyed host's coroutines end without their finally.</summary>
        internal static bool LoopRuns(object loopHost, object host)
        {
            return loopHost != null && ReferenceEquals(loopHost, host);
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
