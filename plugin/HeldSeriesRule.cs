using System;

namespace CompetitiveRounds
{
    /// <summary>
    /// Whether a 2v2 series id that this process still holds says anything about
    /// the room this seat is in. The id outlives its room: an exit nobody
    /// confirmed keeps it, because the way back into a dropped 2v2 needs it. So it
    /// can stand while the next room is a 1v1, a 1v2 or an FFA one, and there it
    /// must not decide what happens to that room's game.
    ///
    /// Free of Unity, Photon and BepInEx: tools/client-rules-harness executes it
    /// (suite "heldseries").
    /// </summary>
    internal static class HeldSeriesRule
    {
        /// <summary>True when the held 2v2 series id may speak for this room.
        ///
        /// No id: no. A room whose name is not known: yes, the caution of before
        /// (a game of four must not become a 1v1 result). A 1v2 or FFA room: no,
        /// whatever its properties say. A room named or marked as a 2v2 one: yes.
        /// Every other room (a ranked queue's, a tournament's, one made by code,
        /// the base game's own) is a 1v1 room: no.</summary>
        /// <param name="roomName">The name this seat joined the room under.</param>
        /// <param name="teamProperty">The room carries the 2v2 property (cr_ff).</param>
        /// <param name="heldSeriesId">The 2v2 series id this process holds.</param>
        internal static bool TeamSeriesSpeaks(string roomName, bool teamProperty, string heldSeriesId)
        {
            if (string.IsNullOrEmpty(heldSeriesId)) return false;
            if (string.IsNullOrEmpty(roomName)) return true;
            if (roomName.StartsWith(RoomModeLabels.OvtPrefix, StringComparison.Ordinal)
                || roomName.StartsWith(RoomModeLabels.FfaPrefix, StringComparison.Ordinal)) return false;
            return teamProperty || roomName.StartsWith(RoomModeLabels.TeamPrefix, StringComparison.Ordinal);
        }

        /// <summary>True when the name is one the server gives a 2v2, 1v2 or FFA
        /// room: no game played there is sent as a 1v1 result. A name that is not
        /// known says nothing: no.</summary>
        /// <param name="roomName">The name this seat joined the room under.</param>
        internal static bool NamesAnotherMode(string roomName)
        {
            return !string.IsNullOrEmpty(roomName)
                && (roomName.StartsWith(RoomModeLabels.TeamPrefix, StringComparison.Ordinal)
                    || roomName.StartsWith(RoomModeLabels.OvtPrefix, StringComparison.Ordinal)
                    || roomName.StartsWith(RoomModeLabels.FfaPrefix, StringComparison.Ordinal));
        }
    }
}
