using System;

namespace CompetitiveRounds
{
    /// <summary>
    /// Whether a room is ranked by its kind: one the server issued (a ranked
    /// queue's, a tournament's, a 2v2, 1v2 or FFA lobby's). There the opponent's
    /// own ranked setting is not asked. A room made by code or by the base game is
    /// not one, and keeps the rule of both players' settings.
    ///
    /// Free of Unity, Photon and BepInEx: tools/client-rules-harness executes it
    /// (suite "rankedroom").
    /// </summary>
    internal static class RankedRoomRules
    {
        /// <param name="roomName">The room's name.</param>
        /// <param name="teamProperty">The room carries the 2v2 property (cr_ff).</param>
        /// <param name="ffaEngine">The FFA engine runs in this room.</param>
        internal static bool ByKind(string roomName, bool teamProperty, bool ffaEngine)
        {
            return teamProperty || ffaEngine
                || Starts(roomName, "ranked_") || Starts(roomName, "sct-")
                || Starts(roomName, RoomModeLabels.TeamPrefix) || Starts(roomName, RoomModeLabels.OvtPrefix);
        }

        private static bool Starts(string name, string prefix)
        {
            return name != null && name.StartsWith(prefix, StringComparison.Ordinal);
        }
    }
}
