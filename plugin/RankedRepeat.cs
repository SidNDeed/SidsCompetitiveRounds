using System;
using System.Collections;

namespace CompetitiveRounds
{
    /// <summary>
    /// The repeat of a Ranked switch that the server did not take: it waits, then asks
    /// whether it still fits, then reads the setting and sends that one.
    ///
    /// Free of Unity, Photon and BepInEx: tools/client-rules-harness executes it
    /// (suite "rankedrepeat").
    /// </summary>
    internal static class RankedRepeat
    {
        internal static IEnumerator After(object wait, Func<bool> fits, Func<bool> setting, Action<bool> send)
        {
            yield return wait;
            if (fits()) send(setting());
        }

        /// <summary>No newer press, the same account, and data consent stands.</summary>
        internal static bool Fits(int press, int newestPress, string account, string accountNow, bool consent)
        {
            return press == newestPress && account == accountNow && consent;
        }
    }
}
