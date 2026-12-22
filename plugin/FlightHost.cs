using System;
using UnityEngine;

namespace CompetitiveRounds
{
    /// <summary>F4 (CLIENT-FOLD-4-FIX1): the game side of InFlightMark. The admin reads run
    /// as coroutines on the plugin's behaviour, so that behaviour is their host; a host
    /// that Unity reports destroyed (UnityEngine.Object's == null) stops its coroutines,
    /// and its mark then refuses no read. The clock is the real-time one, which a paused
    /// game does not stop.</summary>
    internal static class FlightHost
    {
        internal static Func<bool> OfPlugin()
        {
            MonoBehaviour host = Plugin.Instance;
            return () => host == null;
        }

        internal static double Now { get { return Time.realtimeSinceStartup; } }

        /// <summary>M3 (CLIENT-FOLD-4-FIX2): a page's busy mark for an admin request: the
        /// plugin's behaviour as its host, the real-time clock, the admin read's bound.</summary>
        internal static FlightFlag AdminFlag()
        {
            return new FlightFlag(InFlightMark.AdminReadSeconds, () => Now, OfPlugin);
        }
    }
}
