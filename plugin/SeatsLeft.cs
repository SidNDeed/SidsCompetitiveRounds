using System.Globalization;

namespace CompetitiveRounds
{
    /// <summary>
    /// How many fighters were still in a 2v2 room when one had left it, the sender
    /// counted: one more word in the leave report. Of two leaves the server can
    /// tell by it which came first. The word stands outside the report's signature.
    ///
    /// Free of Unity, Photon and BepInEx: tools/client-rules-harness executes it
    /// (suite "seatsleft").
    /// </summary>
    internal static class SeatsLeft
    {
        /// <summary>The number to send: the seats counted, or 0 when one of them has
        /// no readable Steam id or team. Such a seat may be a spectator whose role
        /// could not be read either, and a count with it says nothing.</summary>
        internal static int Sure(int counted, int readable)
        {
            return counted == readable ? counted : 0;
        }

        /// <summary>The word for the address, "" when the number says nothing: 0 is
        /// a list that could not be read or is not sure, and three is the most that a 2v2 room
        /// holds once somebody has left.</summary>
        internal static string Word(int left)
        {
            return left >= 1 && left <= 3 ? "&seats_left=" + left.ToString(CultureInfo.InvariantCulture) : "";
        }
    }
}
