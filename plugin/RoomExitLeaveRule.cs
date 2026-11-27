using System;
using System.Collections.Generic;

namespace CompetitiveRounds
{
    /// <summary>
    /// OVT-LEAVE-1: whether a seat that leaves a mod-issued room sends its
    /// mode's queue leave, and with which cause. Free of Unity, Photon and
    /// BepInEx so the client rules harness executes it (suite "roomexitleave").
    /// The rule carries no mode: each mode that uses it hands it its own
    /// LeaveTable, written from that mode's leave route. Two modes do:
    /// GameStateWatcher's ovt_ room-exit branch, with LeaveTable.Ovt1v2, before
    /// it clears the series id, and its team_ branch, with LeaveTable.Team2v2.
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

            /// <summary>The 2v2 table, from POST /api/v1/team/queue/leave
            /// (main.py team_queue_leave). That route takes no cause and reads
            /// every leave alike: on a series with no recorded game and no live
            /// game evidence it cancels the series as a failed assembly
            /// (pre_match_leaver), refunds its stakes and frees all four seats;
            /// otherwise it takes only the leaver's row and lease. A game counts
            /// as recorded only once its report lands, so after a battle an
            /// untagged leave could cancel a series whose game was played and
            /// whose report has not landed: once a battle started in the room,
            /// nothing is sent. Transport sends nothing in both phases, for the
            /// reason the 1v2 table gives.</summary>
            internal static readonly LeaveTable Team2v2 = new LeaveTable(
                confirmedBattle: null,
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

        /// <summary>Whether a mode whose exit keeps its series belief otherwise
        /// (the 2v2 branch) clears it after this decision: in both confirmed
        /// cells, whatever the cell sends, and in no other. The player's own
        /// confirmed leave ends the seat's belief; a transport loss or an
        /// unclassified way out leaves it as before.</summary>
        internal static bool ClearsBelief(Decision d)
        {
            return string.Equals(d.Why, WhyConfirmed, StringComparison.Ordinal);
        }

        /// <summary>Whether the exit clears the belief while sending nothing,
        /// so the server still holds the seat and the player is told so (the
        /// 2v2 confirmed leave after a battle).</summary>
        internal static bool TellsSeatHeld(Decision d)
        {
            return ClearsBelief(d) && !d.Send;
        }

        /// <summary>The FFA room exit's cause. An in-room cause when a game
        /// started in this room on this seat (gameStartedInRoom: the start, or
        /// the late entry's seed) OR this seat came back into this room by a
        /// readmission claim (readmittedIntoRoom: the server claims a seat back
        /// only into a lobby whose game runs, so the exit is after a battle even
        /// before the late entry seeds the game); the untagged leave otherwise,
        /// which dissolves a lobby that never played. inRoomCause names which
        /// in-room tag (ApiClient.FfaInRoomExitCause).</summary>
        internal static string FfaExitCause(bool gameStartedInRoom, bool readmittedIntoRoom, Func<string> inRoomCause)
        {
            return gameStartedInRoom || readmittedIntoRoom ? inRoomCause() : "";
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
    /// keyed by the room's name and read by that mode's room-exit branch:
    /// - the confirmed leave: set by CompetitiveExit.Request alone, for the room
    ///   it leaves; consumed by the exit that reads it and by any join;
    /// - a battle started: set where a battle starts in that room
    ///   (GameStateWatcher.OnMatchStarted), and at the join of a room whose
    ///   history this process does not know. Sticky: no game-over path and no
    ///   exit clears it; only the join of ANOTHER room drops it, so a lost
    ///   connection and a return into the same room keep it.
    /// A join of a covered room is "before any battle" only when it is the
    /// first landing in this process of the room the mode's poll assembled
    /// last (EveryRoomAssembled, fed by the team and 1v2 polls' ready_join).
    /// Every other way in (the hold return of either mode, a readmission
    /// after a relaunch, a second landing of a pending join, a spectator
    /// join, a ready_join repeated for a room already joined) counts as after
    /// a battle from its first moment, so a way back nobody listed also fails
    /// toward keeping a played series (lessons 276, 283).
    /// The four places that feed the marks (CompetitiveExit.Request, the
    /// start of a battle, the join of a room, the assembly) call the Every*
    /// helpers below, which feed every mode's marks, so a mode added to the
    /// list is fed by all four; each mode's room-exit branch takes only its
    /// own marks.
    /// </summary>
    internal sealed class RoomExitMarks
    {
        /// <summary>The 1v2 rooms' marks.</summary>
        internal static readonly RoomExitMarks Ovt1v2 = new RoomExitMarks("ovt_");

        /// <summary>The 2v2 rooms' marks.</summary>
        internal static readonly RoomExitMarks Team2v2 = new RoomExitMarks("team_");

        /// <summary>Every mode's marks; declared after them, so it holds both.</summary>
        private static readonly RoomExitMarks[] Every = { Ovt1v2, Team2v2 };

        internal static int ModeCount { get { return Every.Length; } }

        internal static bool Holds(RoomExitMarks marks)
        {
            return Array.IndexOf(Every, marks) >= 0;
        }

        /// <summary>CompetitiveExit.Request: the confirmed leave of this room.</summary>
        internal static void EveryConfirmedLeave(string room)
        {
            foreach (var m in Every) m.NoteConfirmedLeave(room);
        }

        /// <summary>The start of a battle in this room.</summary>
        internal static void EveryBattleStarted(string room)
        {
            foreach (var m in Every) m.NoteBattleStarted(room);
        }

        /// <summary>The join of a room.</summary>
        internal static void EveryRoomJoined(string room)
        {
            foreach (var m in Every) m.NoteRoomJoined(room);
        }

        /// <summary>A mode's poll assembled this room in this process (its
        /// ready_join), before the room is staged for the join.</summary>
        internal static void EveryRoomAssembled(string room)
        {
            foreach (var m in Every) m.NoteRoomAssembled(room);
        }

        private readonly string _prefix;
        private string _confirmedRoom;
        private string _battleRoom;
        private string _assembledRoom;
        private readonly HashSet<string> _joined = new HashSet<string>(StringComparer.Ordinal);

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

        internal void NoteRoomAssembled(string room)
        {
            if (Covers(room)) _assembledRoom = room;
        }

        /// <summary>Whether a join of this room now would be its first landing
        /// in this process after this mode assembled it.</summary>
        internal bool IsFirstAssembledLanding(string room)
        {
            return Covers(room)
                   && string.Equals(_assembledRoom, room, StringComparison.Ordinal)
                   && !_joined.Contains(room);
        }

        /// <summary>A landing in room R, in this order of precedence:
        /// (1) a standing battle fact of R stays, and no feed clears it (only
        /// the landing in ANOTHER room drops it); (2) else the fresh case, the
        /// first landing in this process of the room this mode assembled
        /// last, leaves the fact unset; (3) else the fact is set: an unknown
        /// history counts as a battle.
        /// The fresh case rests on one claim: no battle can have started in R
        /// before this seat first landed there. It holds for every first
        /// landing, not only the assembly's own request: a 2v2 or 1v2 game
        /// starts only with all its fighters present (Plugin.cs
        /// playersNeededToStart 4 or 3, and the force start's counted >= need),
        /// the server issues exactly that many fighter seats with this seat
        /// among them, and spectators are admitted only once the match is live
        /// and spawn no fighter. So the fresh case lives until a landing, and
        /// any landing ends it, the landing in another room included (a
        /// tournament, ranked or FFA room); it ends without a landing when the
        /// mode assembles another room. An assembly
        /// whose join never landed followed by a hold return into the same room
        /// therefore reads fresh, which the same claim makes right: without
        /// this seat's landing no battle could start there.</summary>
        internal void NoteRoomJoined(string room)
        {
            _confirmedRoom = null;
            bool fresh = IsFirstAssembledLanding(room);
            _assembledRoom = null;
            if (!string.Equals(_battleRoom, room, StringComparison.Ordinal)) _battleRoom = null;
            if (!Covers(room)) return;
            // The unknown history fails toward "a battle started".
            if (!fresh) _battleRoom = room;
            _joined.Add(room);
        }

        /// <summary>The exit reads both facts. It consumes the confirmed leave
        /// and never the battle fact: a lost connection followed by a return
        /// into the same room must still read "a battle started".</summary>
        internal void TakeAtExit(string room, out bool battleStarted, out bool confirmedLeave)
        {
            battleStarted = _battleRoom != null && string.Equals(_battleRoom, room, StringComparison.Ordinal);
            confirmedLeave = _confirmedRoom != null && string.Equals(_confirmedRoom, room, StringComparison.Ordinal);
            _confirmedRoom = null;
        }
    }
}
