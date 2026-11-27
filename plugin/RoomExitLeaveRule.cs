using System;

namespace CompetitiveRounds
{
    /// <summary>
    /// OVT-LEAVE-1: whether a seat that leaves a mod-issued room sends its
    /// mode's queue leave, and with which cause. Free of Unity, Photon and
    /// BepInEx so the client rules harness executes it (suite "roomexitleave").
    /// The rule carries no mode: each mode that uses it hands it its own
    /// LeaveTable, written from that mode's leave route. Today one mode does:
    /// GameStateWatcher's ovt_ room-exit branch, with LeaveTable.Ovt1v2, before
    /// it clears the series id.
    ///
    /// The order of the checks, for every table:
    ///   fence empty                          -> nothing ("no fence")
    ///   that mode's leave already in flight  -> nothing ("in flight")
    ///   confirmed leave                      -> the table's confirmed cell for the phase ("confirmed")
    ///   a recorded transport cause           -> the table's transport cell for the phase ("transport")
    ///   anything else                        -> nothing ("unclassified")
    /// A cell that holds null sends nothing.
    /// </summary>
    internal static class RoomExitLeaveRule
    {
        internal const string WhyNoFence = "no fence";
        internal const string WhyInFlight = "in flight";
        internal const string WhyConfirmed = "confirmed";
        internal const string WhyTransport = "transport";
        internal const string WhyUnclassified = "unclassified";

        internal const string PhaseBattle = "battle started";
        internal const string PhaseNoBattle = "no battle yet";

        /// <summary>One mode's causes, by the way out and the phase. Null in a
        /// cell sends nothing; "" sends the untagged leave.</summary>
        internal sealed class LeaveTable
        {
            internal LeaveTable(string confirmedBattle, string confirmedNoBattle,
                                string transportBattle, string transportNoBattle)
            {
                ConfirmedBattle = confirmedBattle; ConfirmedNoBattle = confirmedNoBattle;
                TransportBattle = transportBattle; TransportNoBattle = transportNoBattle;
            }

            internal string ConfirmedBattle { get; }
            internal string ConfirmedNoBattle { get; }
            internal string TransportBattle { get; }
            internal string TransportNoBattle { get; }

            /// <summary>The 1v2 table, from POST /api/v1/ovt/queue/leave
            /// (main.py ovt_queue_leave). An empty cause on a series with no
            /// recorded game dissolves the group and frees all three seats; an
            /// in-room tag keeps the series and takes only the leaver's row and
            /// lease. A game counts as recorded only once its report lands, so a
            /// game played but not yet reported still reads as none: once a
            /// battle started in the room, only the in-room tag is sent.
            /// Transport sends nothing in both phases: a readmission claim
            /// re-acquires a lease of the same series, a fenced leave landing
            /// after the claim would release it, and no line orders the two.</summary>
            internal static readonly LeaveTable Ovt1v2 = new LeaveTable(
                confirmedBattle: TransportExit.InRoomExitTag,
                confirmedNoBattle: "",
                transportBattle: null,
                transportNoBattle: null);
        }

        internal readonly struct Decision
        {
            internal Decision(bool send, string cause, string phase, string why)
            {
                Send = send; Cause = cause; Phase = phase; Why = why;
            }

            /// <summary>True when the leave is sent.</summary>
            internal bool Send { get; }

            /// <summary>The cause sent: null when nothing is sent, "" for the
            /// untagged leave.</summary>
            internal string Cause { get; }

            internal string Phase { get; }
            internal string Why { get; }
        }

        /// <param name="table">The mode's causes.</param>
        /// <param name="fence">The group id this seat holds, copied before any clear.</param>
        /// <param name="leaveInFlight">That mode's leave reads in flight.</param>
        /// <param name="battleStarted">A battle started in this room (RoomExitMarks).</param>
        /// <param name="confirmedLeave">CompetitiveExit.Request ran for this room (RoomExitMarks).</param>
        /// <param name="transportCause">A fresh involuntary transport cause is recorded.</param>
        internal static Decision Decide(LeaveTable table, string fence, bool leaveInFlight,
                                        bool battleStarted, bool confirmedLeave, bool transportCause)
        {
            string phase = battleStarted ? PhaseBattle : PhaseNoBattle;
            if (string.IsNullOrEmpty(fence)) return new Decision(false, null, phase, WhyNoFence);
            if (leaveInFlight) return new Decision(false, null, phase, WhyInFlight);
            if (confirmedLeave)
                return Cell(battleStarted ? table.ConfirmedBattle : table.ConfirmedNoBattle, phase, WhyConfirmed);
            if (transportCause)
                return Cell(battleStarted ? table.TransportBattle : table.TransportNoBattle, phase, WhyTransport);
            return new Decision(false, null, phase, WhyUnclassified);
        }

        private static Decision Cell(string cause, string phase, string why)
        {
            return cause == null ? new Decision(false, null, phase, why) : new Decision(true, cause, phase, why);
        }

        /// <summary>The one log line of every exit the rule decides: the cause
        /// sent or none, the phase and why. It names no player and no id.</summary>
        internal static string LogLine(string tag, Decision d)
        {
            string cause = !d.Send ? "none" : (d.Cause.Length == 0 ? "\"\"" : d.Cause);
            return "[" + tag + "] leave cause=" + cause + " phase=" + d.Phase + " why=" + d.Why;
        }
    }

    /// <summary>
    /// OVT-LEAVE-1: two facts about the room of one mode this seat is in, each
    /// keyed by the room's name and read ONCE by that mode's room-exit branch:
    /// - the confirmed leave: set by CompetitiveExit.Request alone, for the room
    ///   it leaves;
    /// - a battle started: set where a battle first starts in that room
    ///   (GameStateWatcher.OnMatchStarted). Sticky: no game-over path clears it,
    ///   unlike isTracking, which each game's end resets.
    /// TakeAtExit reads both and clears both; a join of any room clears the
    /// mark, and the battle fact of any other room.
    /// </summary>
    internal sealed class RoomExitMarks
    {
        /// <summary>The 1v2 rooms' marks.</summary>
        internal static readonly RoomExitMarks Ovt1v2 = new RoomExitMarks("ovt_");

        private readonly string _prefix;
        private string _confirmedRoom;
        private string _battleRoom;

        internal RoomExitMarks(string prefix) { _prefix = prefix; }

        internal bool Covers(string room)
        {
            return !string.IsNullOrEmpty(room) && room.StartsWith(_prefix, StringComparison.Ordinal);
        }

        internal void NoteConfirmedLeave(string room)
        {
            if (Covers(room)) _confirmedRoom = room;
        }

        internal void NoteBattleStarted(string room)
        {
            if (Covers(room)) _battleRoom = room;
        }

        internal void NoteRoomJoined(string room)
        {
            _confirmedRoom = null;
            if (!string.Equals(_battleRoom, room, StringComparison.Ordinal)) _battleRoom = null;
        }

        internal void TakeAtExit(string room, out bool battleStarted, out bool confirmedLeave)
        {
            battleStarted = _battleRoom != null && string.Equals(_battleRoom, room, StringComparison.Ordinal);
            confirmedLeave = _confirmedRoom != null && string.Equals(_confirmedRoom, room, StringComparison.Ordinal);
            _battleRoom = null;
            _confirmedRoom = null;
        }
    }
}
