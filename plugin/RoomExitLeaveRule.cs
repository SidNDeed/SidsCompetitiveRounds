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

        /// <summary>LEAVE-FREE: a cell holding this sends the mode's room-exit
        /// route (POST /api/v1/team/queue/room-exit or
        /// /api/v1/ranked/queue/room-exit), not its queue leave. It is never
        /// sent as a cause; the hyphen keeps it apart from every cause tag.</summary>
        internal const string RoomExitRoute = "room-exit";

        /// <summary>LEAVE-FREE: the attempts of one room-exit call: one send
        /// and at most two retries.</summary>
        internal const int RoomExitMaxAttempts = 3;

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

            /// <summary>LEAVE-FREE: the 2v2 table. Once a battle started in the
            /// room, a confirmed exit sends POST /api/v1/team/queue/room-exit,
            /// which frees this seat at once; with no battle yet it sends the
            /// untagged fenced POST /api/v1/team/queue/leave. Transport sends
            /// nothing in both phases, as in the 1v2 table.</summary>
            internal static readonly LeaveTable Team2v2 = new LeaveTable(
                confirmedBattle: RoomExitRoute,
                confirmedNoBattle: "",
                transportBattle: null,
                transportNoBattle: null);

            /// <summary>LEAVE-FREE: the ranked 1v1 table. A confirmed exit sends
            /// POST /api/v1/ranked/queue/room-exit in both phases, which releases
            /// this seat's own lease for the series; the seat that stays sends
            /// it at its own confirmed exit. Transport sends nothing.</summary>
            internal static readonly LeaveTable Ranked1v1 = new LeaveTable(
                confirmedBattle: RoomExitRoute,
                confirmedNoBattle: RoomExitRoute,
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

        /// <summary>LEAVE-FREE: whether a failed room-exit attempt is sent
        /// again: only when no HTTP status came back (0, a network error) or
        /// the server answered 5xx. A 4xx is the server's decision and is
        /// never sent again.</summary>
        internal static bool RoomExitRetries(long status)
        {
            return status <= 0 || status >= 500;
        }

        /// <summary>LEAVE-FREE: the one log line of a room-exit call's last
        /// answer. No answer of these calls raises a toast: a 404 (a server
        /// without the route) is this line alone. It names no player and no id.</summary>
        internal static string RoomExitAnswerLine(string tag, bool ok, long status)
        {
            string head = "[" + tag + "] room-exit ";
            if (ok) return head + "sent: the seat is released";
            if (status == 404) return head + "route absent on this server (404): nothing shown";
            if (status >= 400 && status < 500) return head + "refused (" + status + "): not sent again";
            return head + "not confirmed (status " + status + ")";
        }

        /// <summary>LEAVE-FREE: the play bar of a DC report, the ranked
        /// report's own (GameStateWatcher meaningfulPlay) and now the casual
        /// one's: at least 2 half points in the game, or at least one full
        /// round won by either side.</summary>
        internal static bool MeaningfulPlay(int totalPts, int rounds)
        {
            return totalPts >= 2 || rounds >= 1;
        }

        /// <summary>LEAVE-FREE: the casual DC report's play figures, both sides
        /// together: pts in half points of the game, rounds in full rounds won.</summary>
        internal static string CasualDcPlayQuery(int totalPts, int rounds)
        {
            return "&pts=" + totalPts.ToString(System.Globalization.CultureInfo.InvariantCulture)
                 + "&rounds=" + rounds.ToString(System.Globalization.CultureInfo.InvariantCulture);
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

        /// <summary>LEAVE-FREE: the 2v2 rooms' marks.</summary>
        internal static readonly RoomExitMarks Team2v2 = new RoomExitMarks("team_");

        /// <summary>LEAVE-FREE: the ranked 1v1 rooms' marks. Their confirmed
        /// leave carries the series id taken at the leave: the room-bound id
        /// is gone by the time the polled exit reads the marks.</summary>
        internal static readonly RoomExitMarks Ranked1v1 = new RoomExitMarks("ranked_");

        private readonly string _prefix;
        private string _confirmedRoom;
        private string _confirmedFence;
        private string _battleRoom;

        internal RoomExitMarks(string prefix) { _prefix = prefix; }

        internal bool Covers(string room)
        {
            return !string.IsNullOrEmpty(room) && room.StartsWith(_prefix, StringComparison.Ordinal);
        }

        internal void NoteConfirmedLeave(string room)
        {
            NoteConfirmedLeave(room, null);
        }

        /// <summary>The confirmed leave with the series id it is fenced on,
        /// copied at the leave.</summary>
        internal void NoteConfirmedLeave(string room, string fence)
        {
            if (!Covers(room)) return;
            _confirmedRoom = room;
            _confirmedFence = fence;
        }

        internal void NoteBattleStarted(string room)
        {
            if (Covers(room)) _battleRoom = room;
        }

        internal void NoteRoomJoined(string room)
        {
            _confirmedRoom = null;
            _confirmedFence = null;
            if (!string.Equals(_battleRoom, room, StringComparison.Ordinal)) _battleRoom = null;
        }

        internal void TakeAtExit(string room, out bool battleStarted, out bool confirmedLeave)
        {
            string unused;
            TakeAtExit(room, out battleStarted, out confirmedLeave, out unused);
        }

        /// <summary>As above, with the series id the confirmed leave carried
        /// (null without a confirmed leave of this room).</summary>
        internal void TakeAtExit(string room, out bool battleStarted, out bool confirmedLeave, out string confirmedFence)
        {
            battleStarted = _battleRoom != null && string.Equals(_battleRoom, room, StringComparison.Ordinal);
            confirmedLeave = _confirmedRoom != null && string.Equals(_confirmedRoom, room, StringComparison.Ordinal);
            confirmedFence = confirmedLeave ? _confirmedFence : null;
            _battleRoom = null;
            _confirmedRoom = null;
            _confirmedFence = null;
        }
    }
}
