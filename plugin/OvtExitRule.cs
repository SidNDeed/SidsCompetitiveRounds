using System;

namespace CompetitiveRounds
{
    /// <summary>
    /// Report 481: a player who left a 1v2 room in the middle of a series could
    /// not queue again until the server's hold on the seat ran out, because the
    /// room exit told the server nothing. This decides whether that exit is told,
    /// and with which cause.
    ///
    /// Two exits are told. The player's own confirmed leave (CompetitiveExit.Request)
    /// sends the in-room cause. The exit of a player who stayed until another
    /// fighter left a running game, for whom the base game then ends the room, sends
    /// the involuntary one, if the server knows it. A seat whose own connection was
    /// lost may still come back, and after a finished game the leave would have to
    /// wait for that game's report: nothing is sent for them, nor for an exit that
    /// is neither, and the server's own time limits free the seat.
    ///
    /// Both causes say "from inside the room". For them the server frees this seat
    /// alone and keeps the series; the untagged leave could cancel the series for
    /// the other two while its first game is not reported yet. Only the in-room
    /// cause writes a leave record.
    ///
    /// Free of Unity, Photon and BepInEx: tools/client-rules-harness executes it
    /// (suite "ovtexit").
    /// </summary>
    internal static class OvtExitRule
    {
        private static string _confirmedRoom;
        private static string _otherLeftRoom, _otherLeftSeries;

        /// <summary>The player confirmed a leave while in this room.</summary>
        internal static void NoteConfirmedLeave(string roomName)
        {
            _confirmedRoom = roomName;
        }

        /// <summary>Another fighter left this room and nothing holds the seat open:
        /// not a spectator, and a held seat only when its hold has run out.</summary>
        internal static void NoteOtherLeft(string roomName, string heldSeriesId)
        {
            _otherLeftRoom = roomName;
            _otherLeftSeries = heldSeriesId;
        }

        /// <summary>This seat landed in a room, the same one again included: who
        /// left before says nothing about this stay.</summary>
        internal static void NoteJoined()
        {
            _otherLeftRoom = _otherLeftSeries = null;
        }

        /// <summary>What the exit from this room sends: a cause for the 1v2 queue
        /// leave, or null for nothing. Both notes are used up here, so neither
        /// speaks for a later exit.</summary>
        /// <param name="roomName">The room this seat has just left.</param>
        /// <param name="heldSeriesId">The 1v2 series this seat still holds: the
        /// leave names it, and without one there is no seat to free. Another one
        /// than at the other fighter's leave is a newer seat, which stays.</param>
        /// <param name="gameRuns">A game whose first battle has begun is not over.</param>
        /// <param name="connectionLost">This seat's own connection was lost.</param>
        /// <param name="serverKnowsInvoluntary">The server said that it knows the
        /// involuntary cause; to another one it would be the untagged leave.</param>
        internal static string CauseAtExit(string roomName, string heldSeriesId, bool gameRuns,
                                           bool connectionLost, bool serverKnowsInvoluntary)
        {
            string confirmed = _confirmedRoom, otherLeft = _otherLeftRoom, otherLeftSeries = _otherLeftSeries;
            _confirmedRoom = null;
            NoteJoined();
            if (string.IsNullOrEmpty(heldSeriesId) || string.IsNullOrEmpty(roomName)) return null;
            if (!roomName.StartsWith("ovt_", StringComparison.Ordinal)) return null;
            if (string.Equals(confirmed, roomName, StringComparison.Ordinal)) return TransportExit.InRoomExitTag;
            if (!gameRuns || connectionLost || !serverKnowsInvoluntary) return null;
            return string.Equals(otherLeft, roomName, StringComparison.Ordinal)
                   && string.Equals(otherLeftSeries, heldSeriesId, StringComparison.Ordinal)
                ? TransportExit.InRoomInvoluntaryTag : null;
        }
    }
}
