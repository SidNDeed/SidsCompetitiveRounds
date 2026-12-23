using System;

namespace CompetitiveRounds
{
    /// <summary>
    /// Report 481: a player who left a 1v2 room in the middle of a series could
    /// not queue again until the server's hold on the seat ran out, because the
    /// room exit told the server nothing. This decides whether that exit is told,
    /// and with which cause.
    ///
    /// Only the player's own confirmed leave (CompetitiveExit.Request) is told. A
    /// lost connection, a game that ended by itself and the throw to the menu when
    /// another player goes look the same from here, and that seat may still come
    /// back: nothing is sent for them, and the server's own time limits free it.
    ///
    /// The cause is always the in-room one. For it the server frees this seat
    /// alone and keeps the series; the untagged leave could cancel the series for
    /// the other two while its first game is not reported yet.
    ///
    /// Free of Unity, Photon and BepInEx: tools/client-rules-harness executes it
    /// (suite "ovtexit").
    /// </summary>
    internal static class OvtExitRule
    {
        private static string _confirmedRoom;

        /// <summary>The player confirmed a leave while in this room.</summary>
        internal static void NoteConfirmedLeave(string roomName)
        {
            _confirmedRoom = roomName;
        }

        /// <summary>What the exit from this room sends: a cause for the 1v2 queue
        /// leave, or null for nothing. The confirmed leave is used up here, so it
        /// never speaks for a later exit.</summary>
        /// <param name="roomName">The room this seat has just left.</param>
        /// <param name="heldSeriesId">The 1v2 series this seat still holds: the
        /// leave names it, and without one there is no seat to free.</param>
        internal static string CauseAtExit(string roomName, string heldSeriesId)
        {
            string confirmed = _confirmedRoom;
            _confirmedRoom = null;
            if (string.IsNullOrEmpty(heldSeriesId) || string.IsNullOrEmpty(roomName)) return null;
            if (!roomName.StartsWith("ovt_", StringComparison.Ordinal)) return null;
            return string.Equals(confirmed, roomName, StringComparison.Ordinal) ? TransportExit.InRoomExitTag : null;
        }
    }
}
