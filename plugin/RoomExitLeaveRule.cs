using System;
using System.Collections.Generic;
using System.IO;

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
    ///   this room's leave already in flight -> nothing ("in flight")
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
            /// room (RoomExitMarks decide when: the battle fact stands until
            /// another room is joined, and an occupancy this process did not
            /// assemble counts as after a battle), a confirmed exit sends POST
            /// /api/v1/team/queue/room-exit, which frees this seat at once and
            /// moves no series, bet or other seat. The untagged POST
            /// /api/v1/team/queue/leave (main.py team_queue_leave) is sent only
            /// with no battle yet: on a series with no recorded game and no live
            /// game evidence it cancels the series as a failed assembly
            /// (pre_match_leaver) and frees all four seats, and a game counts as
            /// recorded only once its report lands, so after a battle it could
            /// cancel a played series. Transport sends nothing in both phases,
            /// for the reason the 1v2 table gives.</summary>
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
        /// <param name="fence">The series the departing room's record names (PlanExit), null with none.</param>
        /// <param name="leaveInFlight">A leave fenced on this room's series reads in flight (its record's marker).</param>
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

        /// <summary>ROUND-T2 R1: the 2v2 exit's clear of the process-wide
        /// belief `belief`: in a confirmed cell, and only while the belief
        /// names the departing room's own series `fence`. A match for the
        /// next series staged from inside the room keeps its belief.</summary>
        internal static bool ClearsBelief(Decision d, string belief, string fence)
        {
            return ClearsBelief(d) && !string.IsNullOrEmpty(fence)
                   && string.Equals(belief, fence, StringComparison.Ordinal);
        }

        /// <summary>ROUND-T2 R1: the 1v2 exit clears its belief at every way
        /// out, as before, but only while it names the departing room's own
        /// series, or when the room has no record (no room-bound series to
        /// tell the belief apart from).</summary>
        internal static bool ClearsOvtBelief(string belief, string fence)
        {
            return string.IsNullOrEmpty(fence) || string.Equals(belief, fence, StringComparison.Ordinal);
        }

        /// <summary>Whether the exit clears the belief while sending nothing,
        /// so the server still holds the seat and the player is told so (the
        /// 2v2 confirmed leave after a battle).</summary>
        internal static bool TellsSeatHeld(Decision d)
        {
            return ClearsBelief(d) && !d.Send;
        }

        /// <summary>ROUND-T2 R1: what one exit decides, and the series id its
        /// call names.</summary>
        internal readonly struct ExitPlan
        {
            internal ExitPlan(Decision leave, string fence)
            {
                Leave = leave; Fence = fence;
            }

            internal Decision Leave { get; }

            /// <summary>The series id the departing room's record names (null
            /// with no record): the fence of the call the plan sends.</summary>
            internal string Fence { get; }
        }

        /// <summary>ROUND-T2 R1: the exit's one read. The fence, the in-flight
        /// marker, the battle fact and the confirmed leave all come from the
        /// departing room's own record in `marks` (RoomExitMarks), never from
        /// a process-wide series id or in-flight flag: a match for the next
        /// series staged from inside this room, a report that ends a binding,
        /// or another room's leave still in flight changes no other room's
        /// record. The transport cause is the exit's own way out. A record that
        /// cannot be read plans as no fence: nothing is sent.</summary>
        internal static ExitPlan PlanExit(LeaveTable table, RoomExitMarks marks, string room, float now,
                                          bool transportCause)
        {
            bool battleStarted = false, confirmedLeave = false, inFlight = false;
            string fence = null;
            try { marks.TakeAtExit(room, now, out battleStarted, out confirmedLeave, out fence, out inFlight); }
            catch { fence = null; }
            return new ExitPlan(Decide(table, fence, inFlight, battleStarted, confirmedLeave, transportCause), fence);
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

        /// <summary>ROUND-T2 R2: the one send of both room-exit calls, one
        /// attempt at a time. ApiClient.RoomExitSend sends an attempt, gives
        /// its answer to Answered, and sends again only while Answered says
        /// so; then it logs Line (a warning when Warn), shows Notice when it
        /// is not null, and calls its answer with Ok. The harness gives it
        /// answers from a stub transport. At most RoomExitMaxAttempts
        /// attempts; another only after no HTTP status or a 5xx
        /// (RoomExitRetries), never after a 4xx; an attempt refused before it
        /// left this process (a local refusal, a version gate) ends the send.</summary>
        internal sealed class RoomExitAttempts
        {
            private readonly string _tag;

            internal RoomExitAttempts(string tag)
            {
                _tag = tag;
            }

            internal int Sent { get; private set; }
            internal bool Done { get; private set; }
            internal bool Ok { get; private set; }
            internal long Status { get; private set; }

            /// <summary>The answer of the attempt just sent: `status` is the
            /// HTTP status (0: none came); `refusedHere` is an attempt this
            /// process refused before sending. True when another attempt
            /// follows.</summary>
            internal bool Answered(bool ok, long status, bool refusedHere)
            {
                if (Done) return false;
                Sent++;
                Ok = ok;
                Status = ok ? 200 : status;
                if (ok || refusedHere || !RoomExitRetries(Status) || Sent >= RoomExitMaxAttempts)
                {
                    Done = true;
                    return false;
                }
                return true;
            }

            /// <summary>The one line logged for the last answer.</summary>
            internal string Line { get { return RoomExitAnswerLine(_tag, Ok, Status); } }

            /// <summary>The line is a warning unless the call was answered 2xx
            /// or 404 (a server without the route).</summary>
            internal bool Warn { get { return !Ok && Status != 404; } }

            /// <summary>The notice shown for the answer: none, for every
            /// answer (the line is the whole report).</summary>
            internal string Notice { get { return null; } }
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
    /// keyed by the room's name and read by that mode's room-exit branch:
    /// - the confirmed leave: set by CompetitiveExit.Request alone, for the room
    ///   it leaves; consumed by the exit that reads it and by any join;
    /// - a battle started: set where a battle starts in that room
    ///   (GameStateWatcher.OnMatchStarted), and at a landing in a room whose
    ///   history is not known to be empty. Sticky: no game-over path and no
    ///   exit clears it; only a landing in ANOTHER room drops it, so a lost
    ///   connection and a return into the same room keep it.
    /// A landing in a covered room is "before any battle" only when the mode's
    /// poll assembled that room last (EveryRoomAssembled, fed by the team and
    /// 1v2 polls' ready_join), this process has not landed there, AND the
    /// installation's record of landings (RoomLandingRecord, kept on disk)
    /// does not hold it. The assembly alone shows only that a match answer
    /// came: a recovery after the game is started again receives the same
    /// answer for the room of its running series, and only the record knows
    /// that this installation was there before. Every other way in (the hold
    /// return of either mode, a recovery, a second landing of a pending join,
    /// a ready_join repeated for a room already landed in) counts as after a
    /// battle, so a way back nobody listed fails toward keeping a played
    /// series (lessons 276, 283). A spectator's landing holds no seat: it
    /// changes no mark and is not recorded (EveryRoomJoined's spectator flag).
    /// What remains: the game started again on ANOTHER installation, or with
    /// the record lost or unreadable, reads a played room fresh.
    /// The four places that feed the marks (CompetitiveExit.Request, the
    /// start of a battle, the landing in a room, the assembly) call the Every*
    /// helpers below, which feed every mode's marks, so a mode added to the
    /// list is fed by all four; each mode's room-exit branch takes only its
    /// own marks.
    /// </summary>
    internal sealed class RoomExitMarks
    {
        /// <summary>The installation's record of landings the two static marks
        /// read. Memory only until ApiClient.Initialize attaches the record on
        /// disk (AttachRecord), which happens before any poll can assemble a
        /// room.</summary>
        private static RoomLandingRecord _installation = RoomLandingRecord.InMemory(() => DateTime.UtcNow);

        /// <summary>The 1v2 rooms' marks.</summary>
        internal static readonly RoomExitMarks Ovt1v2 = new RoomExitMarks("ovt_", null);

        /// <summary>The 2v2 rooms' marks.</summary>
        internal static readonly RoomExitMarks Team2v2 = new RoomExitMarks("team_", null);

        /// <summary>Every mode's marks; declared after them, so it holds both.</summary>
        private static readonly RoomExitMarks[] Every = { Ovt1v2, Team2v2 };

        internal static int ModeCount { get { return Every.Length; } }

        internal static bool Holds(RoomExitMarks marks)
        {
            return Array.IndexOf(Every, marks) >= 0;
        }

        /// <summary>The record the static marks read from now on; it is read
        /// here, once, so the first landing of this process already sees it.</summary>
        internal static void AttachRecord(RoomLandingRecord record)
        {
            if (record == null) return;
            try { record.Load(); } catch { }
            // the record over the store stands even if Load could not finish
            // (it sets an empty record on every path; this is the backstop),
            // never the one in memory
            _installation = record;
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

        /// <summary>The landing in a room. A spectator's landing holds no seat,
        /// so it shows nothing about one: no mark changes and nothing is
        /// recorded (the broadcast seat lands in rooms all day).</summary>
        internal static void EveryRoomJoined(string room, bool spectator)
        {
            if (spectator) return;
            foreach (var m in Every) m.NoteRoomJoined(room);
        }

        /// <summary>A mode's poll assembled this room (its ready_join), before
        /// the room is staged for the join.</summary>
        internal static void EveryRoomAssembled(string room)
        {
            foreach (var m in Every) m.NoteRoomAssembled(room);
        }

        /// <summary>LEAVE-FREE: the ranked 1v1 rooms' marks. They stand
        /// OUTSIDE the Every list, over a record of their own in memory: no
        /// poll assembles a ranked room, the ranked table sends the same in
        /// both phases, and the installation's record of landings stays the
        /// 2v2 and 1v2 rooms' alone. Their three feeds (the confirmed leave,
        /// the landing, the battle start) call them by name beside the Every*
        /// helpers. Their series comes from the binding's one writer
        /// (ApiClient.PublishActiveSeries), through BindEverySeries, and stays
        /// when a game's report ends the binding (ROUND-T2 R1, M2).</summary>
        internal static readonly RoomExitMarks Ranked1v1 = new RoomExitMarks("ranked_");

        /// <summary>ROUND-T2 R1: a path into a room names the series that
        /// room's exit call names: the 2v2 and 1v2 ready_join answers, their
        /// continuation answers (the same room, a new series), a readmission
        /// or a return after a relaunch (TeamHoldReturn.Stage), and the ranked
        /// binding (ApiClient.PublishActiveSeries). Only the mode covering the
        /// room keeps it; every other room's record is untouched.</summary>
        internal static void BindEverySeries(string room, string series)
        {
            foreach (var m in Every) m.BindSeries(room, series);
            Ranked1v1.BindSeries(room, series);
        }

        /// <summary>The longest a leave reads in flight without its answer:
        /// ApiClient's LEAVE_STUCK_TIMEOUT, so an answer that never comes (its
        /// coroutine host gone) holds no exit for longer.</summary>
        internal const float LeaveInFlightBound = 45f;

        private readonly string _prefix;
        private readonly RoomLandingRecord _record;
        private string _confirmedRoom;
        private string _battleRoom;
        // ROUND-T2 R1: the battle fact of a confirmed departure not yet planned,
        // carried through another room's landing to that room's own exit.
        private string _pendingBattleRoom;
        // ROUND-T2 R1: each room's own series and in-flight marker, by the
        // room's name. A landing in another room ends both (NoteRoomJoined).
        private readonly Dictionary<string, string> _series = new Dictionary<string, string>(StringComparer.Ordinal);
        private readonly Dictionary<string, float> _leaveAt = new Dictionary<string, float>(StringComparer.Ordinal);
        private string _assembledRoom;
        private readonly HashSet<string> _joined = new HashSet<string>(StringComparer.Ordinal);

        /// <summary>Marks over a record of their own, empty and in memory (the
        /// harness's single-process cases).</summary>
        internal RoomExitMarks(string prefix) : this(prefix, RoomLandingRecord.InMemory(() => DateTime.UtcNow)) { }

        /// <summary>Marks over a given record; null is the installation's
        /// record (the two static marks). The harness builds a record over a
        /// store it can rebuild, to stand for a process that ends.</summary>
        internal RoomExitMarks(string prefix, RoomLandingRecord record)
        {
            _prefix = prefix;
            _record = record;
        }

        private RoomLandingRecord Record { get { return _record ?? _installation; } }

        internal bool Covers(string room)
        {
            return !string.IsNullOrEmpty(room) && room.StartsWith(_prefix, StringComparison.Ordinal);
        }

        internal void NoteConfirmedLeave(string room)
        {
            if (!Covers(room)) return;
            _confirmedRoom = room;
        }

        /// <summary>ROUND-T2 R1: the series this room's exit call names. A
        /// different series for the same room (a continuation) replaces it and
        /// drops the room's in-flight marker, which was the old series'.</summary>
        internal void BindSeries(string room, string series)
        {
            if (!Covers(room) || string.IsNullOrEmpty(series)) return;
            string had;
            if (_series.TryGetValue(room, out had) && !string.Equals(had, series, StringComparison.Ordinal))
                _leaveAt.Remove(room);
            _series[room] = series;
        }

        /// <summary>The series this room's record names, or null.</summary>
        internal string SeriesOf(string room)
        {
            string s;
            return room != null && _series.TryGetValue(room, out s) ? s : null;
        }

        /// <summary>A leave fenced on `series` was sent: the room whose record
        /// names that series reads it in flight. A series no record names
        /// marks nothing.</summary>
        internal void NoteLeaveSent(string series, float now)
        {
            if (string.IsNullOrEmpty(series)) return;
            foreach (var room in RoomsNaming(series)) _leaveAt[room] = now;
        }

        /// <summary>The leave fenced on `series` was answered, or given up
        /// after its bounded retries: the exit of the room naming it is done,
        /// and that room's record ends (its series and its marker).</summary>
        internal void NoteLeaveEnded(string series)
        {
            if (string.IsNullOrEmpty(series)) return;
            foreach (var room in RoomsNaming(series)) { _series.Remove(room); _leaveAt.Remove(room); }
        }

        /// <summary>This room's own leave reads in flight: sent less than
        /// LeaveInFlightBound seconds ago and not yet answered.</summary>
        internal bool LeaveInFlight(string room, float now)
        {
            float at;
            return room != null && _leaveAt.TryGetValue(room, out at) && now - at < LeaveInFlightBound;
        }

        private List<string> RoomsNaming(string series)
        {
            var rooms = new List<string>();
            foreach (var kv in _series)
                if (string.Equals(kv.Value, series, StringComparison.Ordinal)) rooms.Add(kv.Key);
            return rooms;
        }

        internal void NoteBattleStarted(string room)
        {
            if (Covers(room)) _battleRoom = room;
        }

        internal void NoteRoomAssembled(string room)
        {
            if (Covers(room)) _assembledRoom = room;
        }

        /// <summary>Whether a landing in this room now would be fresh: this
        /// mode assembled it last, this process has not landed there, and the
        /// installation's record does not hold it. The record is the only
        /// witness of what this installation did before this process began.</summary>
        internal bool IsFirstAssembledLanding(string room)
        {
            return Covers(room)
                   && string.Equals(_assembledRoom, room, StringComparison.Ordinal)
                   && !_joined.Contains(room)
                   && !Record.Holds(room);
        }

        /// <summary>Whether the battle fact of this room stands (a read only).</summary>
        internal bool BattleStartedIn(string room)
        {
            return _battleRoom != null && string.Equals(_battleRoom, room, StringComparison.Ordinal);
        }

        /// <summary>A landing in room R, in this order of precedence:
        /// (1) a standing battle fact of R stays, and no feed clears it (only a
        /// landing in ANOTHER room drops it); (2) else the fresh case
        /// (IsFirstAssembledLanding: assembled last by this mode, not landed in
        /// by this process, not on the installation's record) leaves the fact
        /// unset; (3) else the fact is set: an unknown history counts as a
        /// battle. The fresh case claims only this: this installation has not
        /// been in R before. A game starts only with all its fighters present
        /// (Plugin.cs playersNeededToStart 4 or 3, the force start's counted >=
        /// need), so a room this seat was never in has had no battle with it.
        /// The claim fails, and a played room reads fresh, when the game was
        /// started again on another installation or the record was lost or
        /// could not be read. The landing is written to the record here, before
        /// this rule returns, so the next process reads it. Any landing ends
        /// the fresh case (another room's included); another assembly of the
        /// mode ends it without a landing.</summary>
        internal void NoteRoomJoined(string room)
        {
            // ROUND-T2 R1: a departure confirmed in ANOTHER room whose exit is
            // not yet planned keeps its confirmed mark, its battle fact, its
            // series and its marker through this landing, until its own
            // PlanExit; a landing in the confirmed room itself is a new
            // occupancy and clears the mark. At most one such room is kept.
            string pending = _confirmedRoom != null && !string.Equals(_confirmedRoom, room, StringComparison.Ordinal)
                ? _confirmedRoom : null;
            _pendingBattleRoom = pending != null
                && (BattleStartedIn(pending) || string.Equals(_pendingBattleRoom, pending, StringComparison.Ordinal))
                ? pending : null;
            _confirmedRoom = pending;
            EndOtherRooms(room, pending);
            bool fresh = IsFirstAssembledLanding(room);
            _assembledRoom = null;
            if (!string.Equals(_battleRoom, room, StringComparison.Ordinal)) _battleRoom = null;
            if (!Covers(room)) return;
            // The unknown history fails toward "a battle started".
            if (!fresh) _battleRoom = room;
            _joined.Add(room);
            Record.Note(room);
        }

        /// <summary>The exit reads both facts. It consumes its own room's
        /// confirmed-leave mark and never the battle mark, in every cell, the
        /// confirmed leave's included; the battle mark goes only with a landing
        /// in another room, except that a confirmed departure not yet planned
        /// keeps its battle fact to its own exit (ROUND-T2 R1).</summary>
        internal void TakeAtExit(string room, out bool battleStarted, out bool confirmedLeave)
        {
            string unusedSeries;
            bool unusedInFlight;
            TakeAtExit(room, 0f, out battleStarted, out confirmedLeave, out unusedSeries, out unusedInFlight);
        }

        /// <summary>ROUND-T2 R1: the exit's whole read of this room's record:
        /// the two facts as above, the series the room's record names (null
        /// with none), and whether this room's own leave reads in flight. The
        /// series stays: the record ends when the leave sent for it is answered
        /// or given up (NoteLeaveEnded), or at a landing in another room; a
        /// transport or unclassified exit keeps it for the return.</summary>
        internal void TakeAtExit(string room, float now, out bool battleStarted, out bool confirmedLeave,
                                 out string series, out bool leaveInFlight)
        {
            battleStarted = (_battleRoom != null && string.Equals(_battleRoom, room, StringComparison.Ordinal))
                            || (_pendingBattleRoom != null && string.Equals(_pendingBattleRoom, room, StringComparison.Ordinal));
            confirmedLeave = _confirmedRoom != null && string.Equals(_confirmedRoom, room, StringComparison.Ordinal);
            series = SeriesOf(room);
            leaveInFlight = LeaveInFlight(room, now);
            if (confirmedLeave) _confirmedRoom = null;
            if (string.Equals(_pendingBattleRoom, room, StringComparison.Ordinal)) _pendingBattleRoom = null;
        }

        private void EndOtherRooms(string room, string keep)
        {
            var gone = new List<string>();
            foreach (var k in _series.Keys)
                if (!string.Equals(k, room, StringComparison.Ordinal) && !string.Equals(k, keep, StringComparison.Ordinal)) gone.Add(k);
            foreach (var k in _leaveAt.Keys)
                if (!string.Equals(k, room, StringComparison.Ordinal) && !string.Equals(k, keep, StringComparison.Ordinal)) gone.Add(k);
            foreach (var k in gone) { _series.Remove(k); _leaveAt.Remove(k); }
        }
    }

    /// <summary>
    /// OVT-LEAVE-1 fix 2: the rooms this installation has landed in (covered
    /// rooms only, the room's name and the time, nothing else), kept in the
    /// mod's installation state folder beside the match-report outbox
    /// (BepInEx config, FileName below), so a game started again still knows
    /// where this seat was. At most MaxRooms rooms and nothing older than
    /// MaxAge, pruned at each write. It is read once, when the record is
    /// attached; each landing writes it whole (a temp file, then a replace).
    /// FAILURE DIRECTIONS. A write that fails is logged once and changes
    /// nothing in this process (the marks' own memory still knows the room);
    /// the next process then lacks that room. A record that cannot be read or
    /// parsed counts as empty and is logged once. Both fail toward "fresh":
    /// a played room can read "before any battle", and a confirmed leave there
    /// sends the untagged leave. The live routes cancel on it only in these
    /// states (main.py at a07b60b5): the 1v2 leave while the series is active
    /// with no recorded game, the leave carries no in-room cause, the server's
    /// start-up window is past and no game is positively live (58058-58071);
    /// the 2v2 leave while the leaver's row is matched or ready with a series,
    /// the series has no recorded team match and no game is positively live
    /// (53616-53621, the cancel at 53628-53635; that route reads no cause).
    /// A name the parser could not read back (a TAB, CR or LF in it) is left
    /// out of the file and logged once; the marks' memory still knows it.
    /// </summary>
    internal sealed class RoomLandingRecord
    {
        internal const string FileName = "CompetitiveRounds.room-landings.tsv";
        internal const string Header = "# CompetitiveRounds room landings v1";
        internal const int MaxRooms = 64;
        /// <summary>The largest unix second a DateTime holds (9999-12-31T23:59:59Z);
        /// a line beyond it is refused by TryParse.</summary>
        internal const long MaxUnixSeconds = 253402300799L;
        internal static readonly TimeSpan MaxAge = TimeSpan.FromHours(24);

        private readonly Func<string> _read;     // null: no record yet
        private readonly Action<string> _write;
        private readonly Func<DateTime> _clock;  // UTC
        private readonly Action<string> _log;
        private Dictionary<string, DateTime> _rooms;
        private bool _readLogged, _writeLogged, _nameLogged;
        /// <summary>What a name may not hold: the file's own separators.</summary>
        private static readonly char[] Unwritable = { '\t', '\r', '\n' };

        internal RoomLandingRecord(Func<string> read, Action<string> write, Func<DateTime> clock, Action<string> log)
        {
            _read = read; _write = write; _clock = clock; _log = log;
        }

        /// <summary>A record with no file behind it.</summary>
        internal static RoomLandingRecord InMemory(Func<DateTime> clock)
        {
            return new RoomLandingRecord(() => null, s => { }, clock, s => { });
        }

        /// <summary>The record on disk at `path`.</summary>
        internal static RoomLandingRecord OnDisk(string path, Action<string> log)
        {
            return new RoomLandingRecord(
                () => File.Exists(path) ? File.ReadAllText(path) : null,
                text =>
                {
                    string tmp = path + ".tmp";
                    File.WriteAllText(tmp, text);
                    if (File.Exists(path)) File.Replace(tmp, path, null);
                    else File.Move(tmp, path);
                },
                () => DateTime.UtcNow, log);
        }

        /// <summary>Read the record once (later calls do nothing).</summary>
        internal void Load()
        {
            if (_rooms != null) return;
            string text = null;
            try { text = _read(); }
            catch (Exception ex)
            {
                _rooms = new Dictionary<string, DateTime>(StringComparer.Ordinal);
                Once(ref _readLogged, "[ROOM-LANDINGS] the record could not be read; it counts as empty (" + ex.GetType().Name + ")");
                return;
            }
            Dictionary<string, DateTime> rooms = null;
            bool parsed = true;
            if (text != null)
            {
                // The parse is a pure step over a file this code may not have
                // written: ANY failure of it, a refusal or an exception, counts
                // as "cannot be parsed" (empty, logged once), and _rooms is set
                // on every path, so the next landing writes a whole record.
                try { parsed = TryParse(text, out rooms); }
                catch (Exception) { parsed = false; }
            }
            if (text == null || !parsed || rooms == null)
            {
                if (text != null) Once(ref _readLogged, "[ROOM-LANDINGS] the record could not be parsed; it counts as empty");
                rooms = new Dictionary<string, DateTime>(StringComparer.Ordinal);
            }
            _rooms = rooms;
        }

        /// <summary>Whether this installation landed in `room` within MaxAge.</summary>
        internal bool Holds(string room)
        {
            Load();
            DateTime at;
            return !string.IsNullOrEmpty(room) && _rooms.TryGetValue(room, out at) && _clock() - at <= MaxAge;
        }

        /// <summary>Record a landing in `room` now, prune, write the record whole.</summary>
        internal void Note(string room)
        {
            if (string.IsNullOrEmpty(room)) return;
            if (room.IndexOfAny(Unwritable) >= 0) { Once(ref _nameLogged, "[ROOM-LANDINGS] a room name the record cannot hold was left out"); return; }
            Load();
            DateTime now = _clock();
            _rooms[room] = now;
            Prune(_rooms, now, room);   // P2-N2: the room just noted is never the one pruned
            try { _write(Format(_rooms)); }
            catch (Exception ex)
            {
                Once(ref _writeLogged, "[ROOM-LANDINGS] the record could not be written; this process still knows the room (" + ex.GetType().Name + ")");
            }
        }

        internal int Count { get { Load(); return _rooms.Count; } }

        private void Once(ref bool logged, string line)
        {
            if (logged) return;
            logged = true;
            try { _log(line); } catch { }
        }

        /// <summary>Drop rooms older than MaxAge, then the oldest beyond MaxRooms. `keep` (the
        /// room a landing just noted) is never dropped: with rooms stamped ahead of the
        /// clock (a clock set back) it would otherwise be the oldest (P2-N2).</summary>
        internal static void Prune(Dictionary<string, DateTime> rooms, DateTime now, string keep = null)
        {
            var old = new List<string>();
            foreach (var kv in rooms) if (now - kv.Value > MaxAge) old.Add(kv.Key);
            foreach (var k in old) rooms.Remove(k);
            while (rooms.Count > MaxRooms)
            {
                string oldest = null;
                DateTime at = DateTime.MaxValue;
                foreach (var kv in rooms)
                    if (!string.Equals(kv.Key, keep, StringComparison.Ordinal)
                        && (kv.Value < at || (kv.Value == at && string.CompareOrdinal(kv.Key, oldest) < 0))) { oldest = kv.Key; at = kv.Value; }
                rooms.Remove(oldest);
            }
        }

        /// <summary>The header, then one line per room: name TAB unix seconds, oldest first.</summary>
        internal static string Format(Dictionary<string, DateTime> rooms)
        {
            var list = new List<KeyValuePair<string, DateTime>>(rooms);
            list.Sort((a, b) => a.Value != b.Value ? a.Value.CompareTo(b.Value) : string.CompareOrdinal(a.Key, b.Key));
            var sb = new System.Text.StringBuilder();
            sb.Append(Header).Append('\n');
            foreach (var kv in list)
            {
                long s = (long)(kv.Value - Epoch).TotalSeconds;
                sb.Append(kv.Key).Append('\t').Append(s.ToString(System.Globalization.CultureInfo.InvariantCulture)).Append('\n');
            }
            return sb.ToString();
        }

        /// <summary>The whole text, or false: a first line other than the
        /// header, or any line that is not a name, a TAB and whole seconds.</summary>
        internal static bool TryParse(string text, out Dictionary<string, DateTime> rooms)
        {
            rooms = new Dictionary<string, DateTime>(StringComparer.Ordinal);
            var lines = text.Replace("\r\n", "\n").Split('\n');
            if (lines.Length == 0 || lines[0] != Header) return false;
            for (int i = 1; i < lines.Length; i++)
            {
                string ln = lines[i];
                if (ln.Length == 0) continue;
                int tab = ln.IndexOf('\t');
                long s;
                if (tab <= 0 || ln.IndexOf('\t', tab + 1) >= 0
                    || !long.TryParse(ln.Substring(tab + 1), System.Globalization.NumberStyles.None,
                                      System.Globalization.CultureInfo.InvariantCulture, out s)
                    || s > MaxUnixSeconds)
                    return false;
                rooms[ln.Substring(0, tab)] = Epoch.AddSeconds(s);
            }
            return true;
        }

        private static readonly DateTime Epoch = new DateTime(1970, 1, 1, 0, 0, 0, DateTimeKind.Utc);
    }
}
