using System;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>OVT-LEAVE-1 turn 2: the room-exit leave rule (RoomExitLeaveRule.cs) with
    /// the 2v2 table, executed by the client harness as suite "roomexitleave2v2". The
    /// 32 combinations of the rule's five inputs are written out below as the expected
    /// column, row by row, and not derived from the rule; then the team room's marks,
    /// the helpers that feed every mode's marks, and the flows of a team room. Every
    /// case prints what it measured in got=. The 1v2 suite (roomexitleave) is not
    /// touched by this file.</summary>
    internal static class RoomExitLeaveTeamCases
    {
        internal sealed class SelfTestResult
        {
            internal int Passed;
            internal int Failed;
            internal readonly StringBuilder Report = new StringBuilder();
        }

        private const string Fence = "team-series-under-test";
        private const string Room = "team_room-under-test";
        private const string OtherRoom = "team_another-room";
        private const string OvtRoom = "ovt_room-under-test";

        // fence set, in flight, battle started, confirmed leave, transport cause -> sent cause (null = nothing), why
        private static readonly object[][] Table =
        {
            new object[] { false, false, false, false, false, null, "no fence" },
            new object[] { false, false, false, false, true,  null, "no fence" },
            new object[] { false, false, false, true,  false, null, "no fence" },
            new object[] { false, false, false, true,  true,  null, "no fence" },
            new object[] { false, false, true,  false, false, null, "no fence" },
            new object[] { false, false, true,  false, true,  null, "no fence" },
            new object[] { false, false, true,  true,  false, null, "no fence" },
            new object[] { false, false, true,  true,  true,  null, "no fence" },
            new object[] { false, true,  false, false, false, null, "no fence" },
            new object[] { false, true,  false, false, true,  null, "no fence" },
            new object[] { false, true,  false, true,  false, null, "no fence" },
            new object[] { false, true,  false, true,  true,  null, "no fence" },
            new object[] { false, true,  true,  false, false, null, "no fence" },
            new object[] { false, true,  true,  false, true,  null, "no fence" },
            new object[] { false, true,  true,  true,  false, null, "no fence" },
            new object[] { false, true,  true,  true,  true,  null, "no fence" },
            new object[] { true,  true,  false, false, false, null, "in flight" },
            new object[] { true,  true,  false, false, true,  null, "in flight" },
            new object[] { true,  true,  false, true,  false, null, "in flight" },
            new object[] { true,  true,  false, true,  true,  null, "in flight" },
            new object[] { true,  true,  true,  false, false, null, "in flight" },
            new object[] { true,  true,  true,  false, true,  null, "in flight" },
            new object[] { true,  true,  true,  true,  false, null, "in flight" },
            new object[] { true,  true,  true,  true,  true,  null, "in flight" },
            new object[] { true,  false, false, false, false, null, "unclassified" },
            new object[] { true,  false, false, false, true,  null, "transport" },
            new object[] { true,  false, false, true,  false, "",   "confirmed" },
            new object[] { true,  false, false, true,  true,  "",   "confirmed" },
            new object[] { true,  false, true,  false, false, null, "unclassified" },
            new object[] { true,  false, true,  false, true,  null, "transport" },
            new object[] { true,  false, true,  true,  false, null, "confirmed" },
            new object[] { true,  false, true,  true,  true,  null, "confirmed" },
        };

        internal static SelfTestResult SelfTest()
        {
            var r = new SelfTestResult();
            TableCases(r);
            MarkCases(r);
            EveryModeCases(r);
            FlowCases(r);
            FenceCases(r);
            ShapeCases(r);
            ReturnCases(r);
            HeldCases(r);
            FfaExitCases(r);
            // the static marks are left as a fresh seat holds them
            RoomExitMarks.EveryRoomJoined(null);
            return r;
        }

        // ---- fix 1: the battle fact survives an exit, and an unknown history is a battle ------

        private static RoomExitLeaveRule.Decision ExitOf(RoomExitMarks m, string room, RoomExitLeaveRule.LeaveTable t, bool transport)
        {
            bool b, c;
            m.TakeAtExit(room, out b, out c);
            return RoomExitLeaveRule.Decide(t, Fence, false, b, c, transport);
        }

        private static void ReturnCases(SelfTestResult r)
        {
            var team = RoomExitLeaveRule.LeaveTable.Team2v2;
            var ovt = RoomExitLeaveRule.LeaveTable.Ovt1v2;
            string tag = TransportExit.InRoomExitTag;

            // battle, a lost connection's exit, the same room joined again, a confirmed leave
            var m = new RoomExitMarks("team_");
            m.NoteRoomAssembled(Room); m.NoteRoomJoined(Room); m.NoteBattleStarted(Room);
            var lost = ExitOf(m, Room, team, true);
            m.NoteRoomJoined(Room); m.NoteConfirmedLeave(Room);
            var d = ExitOf(m, Room, team, false);
            Check(r, "every mode: 2v2, a battle, a lost connection's exit, the same room joined again, a confirmed leave -> nothing (the battle fact stands)",
                  Is(lost, null, "transport") && Is(d, null, "confirmed") && d.Phase == RoomExitLeaveRule.PhaseBattle, Got(d));

            m = new RoomExitMarks("ovt_");
            m.NoteRoomAssembled(OvtRoom); m.NoteRoomJoined(OvtRoom); m.NoteBattleStarted(OvtRoom);
            lost = ExitOf(m, OvtRoom, ovt, true);
            m.NoteRoomJoined(OvtRoom); m.NoteConfirmedLeave(OvtRoom);
            d = ExitOf(m, OvtRoom, ovt, false);
            Check(r, "every mode: 1v2, a battle, a lost connection's exit, the same room joined again, a confirmed leave -> the in-room tag (the battle fact stands)",
                  Is(lost, null, "transport") && Is(d, tag, "confirmed"), Got(d));

            // fresh marks (a relaunch), the hold return's join, a confirmed leave
            m = new RoomExitMarks("team_");
            m.NoteRoomJoined(Room); m.NoteConfirmedLeave(Room);
            d = ExitOf(m, Room, team, false);
            Check(r, "every mode: 2v2, fresh marks (a relaunch), the hold return's join, a confirmed leave -> nothing (an unknown history counts as a battle)",
                  Is(d, null, "confirmed") && d.Phase == RoomExitLeaveRule.PhaseBattle, Got(d));

            m = new RoomExitMarks("ovt_");
            m.NoteRoomJoined(OvtRoom); m.NoteConfirmedLeave(OvtRoom);
            d = ExitOf(m, OvtRoom, ovt, false);
            Check(r, "every mode: 1v2, fresh marks (a relaunch), the hold return's join, a confirmed leave -> the in-room tag (an unknown history counts as a battle)",
                  Is(d, tag, "confirmed"), Got(d));

            // an assembled room landed a second time in this process (a ready_join repeated, a
            // pending join landing again), no battle seen, a confirmed leave
            m = new RoomExitMarks("team_");
            m.NoteRoomAssembled(Room); m.NoteRoomJoined(Room);
            ExitOf(m, Room, team, true);
            m.NoteRoomAssembled(Room); m.NoteRoomJoined(Room); m.NoteConfirmedLeave(Room);
            d = ExitOf(m, Room, team, false);
            Check(r, "every mode: 2v2, the assembled room's second landing in this process, a confirmed leave -> nothing",
                  Is(d, null, "confirmed"), Got(d));

            // an assembly of one room makes no other room's join fresh
            m = new RoomExitMarks("team_");
            m.NoteRoomAssembled(OtherRoom); m.NoteRoomJoined(Room); m.NoteConfirmedLeave(Room);
            d = ExitOf(m, Room, team, false);
            Check(r, "every mode: 2v2, one room assembled and another joined, a confirmed leave -> nothing",
                  Is(d, null, "confirmed"), Got(d));

            // control: a fresh assembly, its first landing, a confirmed leave before any battle
            m = new RoomExitMarks("team_");
            m.NoteRoomAssembled(Room); m.NoteRoomJoined(Room); m.NoteConfirmedLeave(Room);
            d = ExitOf(m, Room, team, false);
            var m1 = new RoomExitMarks("ovt_");
            m1.NoteRoomAssembled(OvtRoom); m1.NoteRoomJoined(OvtRoom); m1.NoteConfirmedLeave(OvtRoom);
            var d1 = ExitOf(m1, OvtRoom, ovt, false);
            Check(r, "every mode: control, a fresh assembly's first landing and a confirmed leave before any battle -> the untagged leave in both modes",
                  Is(d, "", "confirmed") && Is(d1, "", "confirmed"), Got(d) + " / " + Got(d1));

            // another room joined (a fresh assembly) drops the first room's battle fact
            m = new RoomExitMarks("team_");
            m.NoteRoomAssembled(Room); m.NoteRoomJoined(Room); m.NoteBattleStarted(Room);
            ExitOf(m, Room, team, false);
            m.NoteRoomAssembled(OtherRoom); m.NoteRoomJoined(OtherRoom);
            bool b, c;
            m.TakeAtExit(Room, out b, out c);
            m.NoteConfirmedLeave(OtherRoom);
            d = ExitOf(m, OtherRoom, team, false);
            Check(r, "every mode: 2v2, another room joined from a fresh assembly drops the first room's battle fact",
                  !b && Is(d, "", "confirmed"), "first room battle=" + YN(b) + " next room " + Got(d));

            // precedence (1): a standing battle fact of the room outlasts a would-be fresh landing
            m = new RoomExitMarks("team_");
            m.NoteBattleStarted(Room); m.NoteRoomAssembled(Room); m.NoteRoomJoined(Room); m.NoteConfirmedLeave(Room);
            d = ExitOf(m, Room, team, false);
            Check(r, "every mode: 2v2, a standing battle fact of the room outlasts the assembly and the first landing of the same room",
                  Is(d, null, "confirmed"), Got(d));

            // the price of the default: a second landing with no battle seen reads after a battle
            m = new RoomExitMarks("team_");
            m.NoteRoomAssembled(Room); m.NoteRoomJoined(Room);
            ExitOf(m, Room, team, false);
            m.NoteRoomJoined(Room); m.NoteConfirmedLeave(Room);
            d = ExitOf(m, Room, team, false);
            Check(r, "every mode: 2v2, a second landing of the same room with no battle seen, a confirmed leave -> nothing (after a battle)",
                  Is(d, null, "confirmed") && d.Phase == RoomExitLeaveRule.PhaseBattle, Got(d));

            // the life of the fresh case: another room assembled ends it before any landing
            m = new RoomExitMarks("team_");
            m.NoteRoomAssembled(Room); m.NoteRoomAssembled(OtherRoom); m.NoteRoomJoined(Room); m.NoteConfirmedLeave(Room);
            d = ExitOf(m, Room, team, false);
            Check(r, "every mode: 2v2, a room assembled, then another assembled, then the first joined -> nothing (the fresh case ended)",
                  Is(d, null, "confirmed"), Got(d));

            // the life of the fresh case: any landing ends it, another room's included
            m = new RoomExitMarks("team_");
            m.NoteRoomAssembled(Room); m.NoteRoomJoined(OtherRoom); m.NoteRoomJoined(Room); m.NoteConfirmedLeave(Room);
            d = ExitOf(m, Room, team, false);
            Check(r, "every mode: 2v2, a room assembled, another room landed first, then the assembled room -> nothing (any landing ends the fresh case)",
                  Is(d, null, "confirmed"), Got(d));

            // the static helper reaches both modes' assembly
            RoomExitMarks.EveryRoomAssembled("team_room-every-asm");
            RoomExitMarks.EveryRoomAssembled("ovt_room-every-asm");
            bool ta = RoomExitMarks.Team2v2.IsFirstAssembledLanding("team_room-every-asm");
            bool oa = RoomExitMarks.Ovt1v2.IsFirstAssembledLanding("ovt_room-every-asm");
            RoomExitMarks.EveryRoomJoined(null);
            Check(r, "every mode: the assembly helper reaches the team marks and the 1v2 marks",
                  ta && oa, "team=" + YN(ta) + " 1v2=" + YN(oa));
        }

        // ---- fix 1, FQ2: the FFA exit reads the readmission as well as the game start --------

        private static void FfaExitCases(SelfTestResult r)
        {
            Func<string> tag = () => TransportExit.InRoomExitTag;
            string rdm = RoomExitLeaveRule.FfaExitCause(false, true, tag);
            Check(r, "ffa exit: a readmitted seat leaving before its late entry seeds the game -> the in-room cause",
                  rdm == TransportExit.InRoomExitTag, "cause=" + (rdm ?? "null"));
            string first = RoomExitLeaveRule.FfaExitCause(false, false, tag);
            Check(r, "ffa exit: control, a first entry before any game -> the untagged leave",
                  first == "", "cause=" + (first ?? "null"));
            string started = RoomExitLeaveRule.FfaExitCause(true, false, tag);
            string both = RoomExitLeaveRule.FfaExitCause(true, true, tag);
            Check(r, "ffa exit: a game started in the room -> the in-room cause, readmitted or not",
                  started == TransportExit.InRoomExitTag && both == TransportExit.InRoomExitTag, "started=" + started + " both=" + both);
        }

        // ---- fix 1, F3: the confirmed exit after a battle tells the player the seat is held ----

        private static void HeldCases(SelfTestResult r)
        {
            int tells = 0;
            bool onlyAfterBattle = true;
            var where = new StringBuilder();
            for (int i = 0; i < 32; i++)
            {
                bool fence = (i & 16) != 0, flight = (i & 8) != 0, battle = (i & 4) != 0, confirmed = (i & 2) != 0, transport = (i & 1) != 0;
                if (!RoomExitLeaveRule.TellsSeatHeld(Decide(fence, flight, battle, confirmed, transport))) continue;
                tells++;
                where.Append(i).Append(' ');
                if (!(fence && !flight && battle && confirmed)) onlyAfterBattle = false;
            }
            Check(r, "2v2 held: the seat-held notice shows in the two confirmed cells after a battle and in no other cell",
                  tells == 2 && onlyAfterBattle, "telling combinations=" + tells + " at " + where.ToString().Trim());
        }

        private static string YN(bool b) { return b ? "yes" : "no"; }

        private static string Shown(string cause) { return cause == null ? "nothing" : (cause.Length == 0 ? "\"\"" : cause); }

        private static string Got(RoomExitLeaveRule.Decision d)
        {
            return "send=" + YN(d.Send) + " cause=" + Shown(d.Send ? d.Cause : null) + " phase=" + d.Phase + " why=" + d.Why;
        }

        private static bool Is(RoomExitLeaveRule.Decision d, string cause, string why)
        {
            bool sendOk = d.Send == (cause != null);
            bool causeOk = cause == null ? d.Cause == null : string.Equals(d.Cause, cause, StringComparison.Ordinal);
            return sendOk && causeOk && string.Equals(d.Why, why, StringComparison.Ordinal);
        }

        private static RoomExitLeaveRule.Decision Decide(bool fence, bool flight, bool battle, bool confirmed, bool transport)
        {
            return RoomExitLeaveRule.Decide(RoomExitLeaveRule.LeaveTable.Team2v2,
                fence ? Fence : null, flight, battle, confirmed, transport);
        }

        // ---- U1 and U7: every combination of the inputs, the expected column written out ----

        private static void TableCases(SelfTestResult r)
        {
            int seen = 0;
            foreach (var row in Table)
            {
                bool fence = (bool)row[0], flight = (bool)row[1], battle = (bool)row[2], confirmed = (bool)row[3], transport = (bool)row[4];
                string cause = (string)row[5], why = (string)row[6];
                var d = Decide(fence, flight, battle, confirmed, transport);
                string name = "2v2 table: fence=" + (fence ? "set" : "empty") + " in flight=" + YN(flight)
                    + " battle=" + YN(battle) + " confirmed=" + YN(confirmed) + " transport=" + YN(transport)
                    + " -> " + Shown(cause) + " (" + why + ")";
                string wantPhase = battle ? RoomExitLeaveRule.PhaseBattle : RoomExitLeaveRule.PhaseNoBattle;
                Check(r, name, Is(d, cause, why) && d.Phase == wantPhase, Got(d));
                seen++;
            }
            var keys = new System.Collections.Generic.HashSet<string>();
            foreach (var row in Table)
                keys.Add(string.Concat((bool)row[0] ? 1 : 0, (bool)row[1] ? 1 : 0, (bool)row[2] ? 1 : 0, (bool)row[3] ? 1 : 0, (bool)row[4] ? 1 : 0));
            Check(r, "2v2 table: the written table holds each of the 32 combinations of the five inputs once",
                  seen == 32 && keys.Count == 32, "rows=" + seen + " distinct=" + keys.Count);

            // only the one cell of the order's 3a sends: a set fence, nothing in flight, a
            // confirmed leave, no battle (with or without a transport cause beside it)
            var sends = new StringBuilder();
            int sent = 0;
            bool onlyThatCell = true;
            for (int i = 0; i < 32; i++)
            {
                bool fence = (i & 16) != 0, flight = (i & 8) != 0, battle = (i & 4) != 0, confirmed = (i & 2) != 0, transport = (i & 1) != 0;
                var d = Decide(fence, flight, battle, confirmed, transport);
                if (!d.Send) continue;
                sent++;
                sends.Append(i).Append(':').Append(Shown(d.Cause)).Append(' ');
                if (!(fence && !flight && !battle && confirmed) || d.Cause != "") onlyThatCell = false;
            }
            Check(r, "2v2 table: only the confirmed leave before any battle sends, and it sends the untagged leave",
                  sent == 2 && onlyThatCell, "sending combinations=" + sent + " " + sends.ToString().Trim());

            // U7: after a battle started, nothing, whatever the other inputs
            int afterBattle = 0;
            for (int i = 0; i < 32; i++)
            {
                bool fence = (i & 16) != 0, flight = (i & 8) != 0, confirmed = (i & 2) != 0, transport = (i & 1) != 0;
                if (Decide(fence, flight, true, confirmed, transport).Send) afterBattle++;
            }
            Check(r, "2v2 integrity: no combination with a battle started sends anything",
                  afterBattle == 0, "sending combinations after a battle=" + afterBattle + " of 16");

            // the ruling's Q1: the belief clears in both confirmed cells and nowhere else
            int clears = 0;
            bool onlyConfirmed = true;
            var where = new StringBuilder();
            for (int i = 0; i < 32; i++)
            {
                bool fence = (i & 16) != 0, flight = (i & 8) != 0, battle = (i & 4) != 0, confirmed = (i & 2) != 0, transport = (i & 1) != 0;
                if (!RoomExitLeaveRule.ClearsBelief(Decide(fence, flight, battle, confirmed, transport))) continue;
                clears++;
                where.Append(i).Append(' ');
                if (!(fence && !flight && confirmed)) onlyConfirmed = false;
            }
            Check(r, "2v2 clear: the belief clears in both confirmed cells (before and after a battle) and in no transport, unclassified, in-flight or no-fence cell",
                  clears == 4 && onlyConfirmed, "clearing combinations=" + clears + " at " + where.ToString().Trim());
        }

        // ---- the team room's marks -------------------------------------------------------

        private static void MarkCases(SelfTestResult r)
        {
            bool b, c;
            var m = new RoomExitMarks("team_");
            m.NoteRoomAssembled(Room);
            m.NoteRoomJoined(Room);
            m.NoteConfirmedLeave(Room);
            m.NoteBattleStarted(Room);
            m.TakeAtExit(Room, out b, out c);
            bool fb = b, fc = c;
            m.TakeAtExit(Room, out b, out c);
            Check(r, "2v2 marks: a team room's exit consumes its confirmed leave and keeps its battle fact",
                  fb && fc && b && !c, "first battle=" + YN(fb) + " confirmed=" + YN(fc) + " second battle=" + YN(b) + " confirmed=" + YN(c));

            m = new RoomExitMarks("team_");
            m.NoteConfirmedLeave(OvtRoom);
            m.NoteBattleStarted(OvtRoom);
            m.TakeAtExit(OvtRoom, out b, out c);
            Check(r, "2v2 marks: a 1v2 room is never marked by the team marks",
                  !b && !c, "battle=" + YN(b) + " confirmed=" + YN(c));

            m = new RoomExitMarks("team_");
            m.NoteRoomAssembled(Room);
            m.NoteRoomJoined(Room);
            m.NoteBattleStarted(Room);
            m.NoteRoomJoined(Room);
            m.TakeAtExit(Room, out b, out c);
            Check(r, "2v2 marks: a rejoin of the same team room keeps its battle fact",
                  b && !c, "battle=" + YN(b) + " confirmed=" + YN(c));

            Check(r, "2v2 marks: the team marks cover the team_ prefix and no other mode's",
                  RoomExitMarks.Team2v2.Covers(Room) && !RoomExitMarks.Team2v2.Covers(OvtRoom)
                  && !RoomExitMarks.Team2v2.Covers("ffa_room") && !RoomExitMarks.Team2v2.Covers("ranked_room")
                  && RoomExitMarks.Ovt1v2.Covers(OvtRoom) && !RoomExitMarks.Ovt1v2.Covers(Room),
                  "team covers team_=" + YN(RoomExitMarks.Team2v2.Covers(Room)) + " ovt_=" + YN(RoomExitMarks.Team2v2.Covers(OvtRoom)));
        }

        // ---- U3: the three feeding places reach every mode's marks -------------------------

        private static void EveryModeCases(SelfTestResult r)
        {
            bool tb, tc, ob, oc;

            RoomExitMarks.EveryRoomJoined(Room);
            RoomExitMarks.EveryConfirmedLeave(Room);
            RoomExitMarks.Team2v2.TakeAtExit(Room, out tb, out tc);
            RoomExitMarks.EveryRoomJoined(OvtRoom);
            RoomExitMarks.EveryConfirmedLeave(OvtRoom);
            RoomExitMarks.Ovt1v2.TakeAtExit(OvtRoom, out ob, out oc);
            Check(r, "every mode: the confirmed-leave helper reaches the team marks and the 1v2 marks",
                  tc && oc, "team=" + YN(tc) + " 1v2=" + YN(oc));

            // fresh assemblies (rooms this process never joined), so the battle
            // fact can come from the battle-start helper alone
            bool tb0, ob0;
            RoomExitMarks.EveryRoomAssembled("team_room-every-battle");
            RoomExitMarks.EveryRoomJoined("team_room-every-battle");
            RoomExitMarks.Team2v2.TakeAtExit("team_room-every-battle", out tb0, out tc);
            RoomExitMarks.EveryBattleStarted("team_room-every-battle");
            RoomExitMarks.Team2v2.TakeAtExit("team_room-every-battle", out tb, out tc);
            RoomExitMarks.EveryRoomAssembled("ovt_room-every-battle");
            RoomExitMarks.EveryRoomJoined("ovt_room-every-battle");
            RoomExitMarks.Ovt1v2.TakeAtExit("ovt_room-every-battle", out ob0, out oc);
            RoomExitMarks.EveryBattleStarted("ovt_room-every-battle");
            RoomExitMarks.Ovt1v2.TakeAtExit("ovt_room-every-battle", out ob, out oc);
            Check(r, "every mode: the battle-start helper reaches the team marks and the 1v2 marks",
                  !tb0 && tb && !ob0 && ob, "team before=" + YN(tb0) + " after=" + YN(tb) + " 1v2 before=" + YN(ob0) + " after=" + YN(ob));

            RoomExitMarks.EveryRoomJoined(Room);
            RoomExitMarks.EveryConfirmedLeave(Room);
            RoomExitMarks.EveryBattleStarted(Room);
            RoomExitMarks.EveryRoomJoined(OtherRoom);
            RoomExitMarks.Team2v2.TakeAtExit(Room, out tb, out tc);
            RoomExitMarks.EveryRoomJoined(OvtRoom);
            RoomExitMarks.EveryConfirmedLeave(OvtRoom);
            RoomExitMarks.EveryBattleStarted(OvtRoom);
            RoomExitMarks.EveryRoomJoined("ovt_another-room");
            RoomExitMarks.Ovt1v2.TakeAtExit(OvtRoom, out ob, out oc);
            Check(r, "every mode: the room-join helper clears the team marks and the 1v2 marks",
                  !tb && !tc && !ob && !oc, "team battle=" + YN(tb) + " confirmed=" + YN(tc) + " 1v2 battle=" + YN(ob) + " confirmed=" + YN(oc));

            // a team room's facts never reach the 1v2 marks, and the other way round
            RoomExitMarks.EveryRoomJoined(Room);
            RoomExitMarks.EveryConfirmedLeave(Room);
            RoomExitMarks.EveryBattleStarted(Room);
            RoomExitMarks.Ovt1v2.TakeAtExit(Room, out ob, out oc);
            RoomExitMarks.EveryRoomJoined(null);
            Check(r, "every mode: a team room's facts never reach the 1v2 marks",
                  !ob && !oc, "1v2 battle=" + YN(ob) + " confirmed=" + YN(oc));

            Check(r, "every mode: the helpers' list holds each mode's marks once",
                  RoomExitMarks.ModeCount == 2 && RoomExitMarks.Holds(RoomExitMarks.Ovt1v2) && RoomExitMarks.Holds(RoomExitMarks.Team2v2),
                  "modes=" + RoomExitMarks.ModeCount + " 1v2=" + YN(RoomExitMarks.Holds(RoomExitMarks.Ovt1v2))
                  + " team=" + YN(RoomExitMarks.Holds(RoomExitMarks.Team2v2)));
        }

        // ---- the flows of a team room -----------------------------------------------------

        private static RoomExitLeaveRule.Decision Exit(RoomExitMarks m, string fence, bool flight, bool transport)
        {
            bool b, c;
            m.TakeAtExit(Room, out b, out c);
            return RoomExitLeaveRule.Decide(RoomExitLeaveRule.LeaveTable.Team2v2, fence, flight, b, c, transport);
        }

        private static void FlowCases(SelfTestResult r)
        {
            var m = new RoomExitMarks("team_");
            m.NoteRoomAssembled(Room);
            m.NoteRoomJoined(Room);
            m.NoteConfirmedLeave(Room);
            var d = Exit(m, Fence, false, false);
            Check(r, "2v2 flow: the first picks, no battle yet, the player's own exit -> the untagged leave",
                  Is(d, "", "confirmed"), Got(d));

            m = new RoomExitMarks("team_");
            m.NoteRoomJoined(Room);
            m.NoteBattleStarted(Room);
            m.NoteConfirmedLeave(Room);
            d = Exit(m, Fence, false, false);
            Check(r, "2v2 flow: game 1 over, the picks of game 2, the player's own exit -> nothing (the route reads every leave alike)",
                  Is(d, null, "confirmed"), Got(d));

            m = new RoomExitMarks("team_");
            m.NoteRoomJoined(Room);
            m.NoteBattleStarted(Room);
            m.NoteConfirmedLeave(Room);
            d = Exit(m, Fence, false, true);
            Check(r, "2v2 flow: a confirmed leave after a battle with a transport cause also recorded -> nothing",
                  Is(d, null, "confirmed"), Got(d));

            m = new RoomExitMarks("team_");
            m.NoteRoomAssembled(Room);
            m.NoteRoomJoined(Room);
            m.NoteConfirmedLeave(Room);
            d = Exit(m, Fence, false, true);
            Check(r, "2v2 flow: a confirmed leave in the first picks with a transport cause also recorded -> the untagged leave",
                  Is(d, "", "confirmed"), Got(d));

            m = new RoomExitMarks("team_");
            m.NoteRoomAssembled(Room);
            m.NoteRoomJoined(Room);
            d = Exit(m, Fence, false, true);
            Check(r, "2v2 flow: a transport loss in the first picks sends nothing",
                  Is(d, null, "transport"), Got(d));

            m = new RoomExitMarks("team_");
            m.NoteRoomJoined(Room);
            m.NoteBattleStarted(Room);
            d = Exit(m, Fence, false, true);
            Check(r, "2v2 flow: a transport loss after a battle sends nothing",
                  Is(d, null, "transport"), Got(d));

            m = new RoomExitMarks("team_");
            m.NoteRoomAssembled(Room);
            m.NoteRoomJoined(Room);
            d = Exit(m, Fence, false, false);
            Check(r, "2v2 flow: a way out with no confirmed leave in the first picks sends nothing (a server cancel, a kick, the game's own button unguarded)",
                  Is(d, null, "unclassified"), Got(d));

            m = new RoomExitMarks("team_");
            m.NoteRoomJoined(Room);
            m.NoteBattleStarted(Room);
            d = Exit(m, Fence, false, false);
            Check(r, "2v2 flow: a way out with no confirmed leave after a battle sends nothing",
                  Is(d, null, "unclassified"), Got(d));

            m = new RoomExitMarks("team_");
            m.NoteRoomJoined(Room);
            m.NoteConfirmedLeave(Room);
            m.NoteRoomJoined(OtherRoom);
            bool b, c;
            m.TakeAtExit(OtherRoom, out b, out c);
            d = RoomExitLeaveRule.Decide(RoomExitLeaveRule.LeaveTable.Team2v2, Fence, false, b, c, false);
            Check(r, "2v2 flow: a confirmed leave of one team room never reaches the exit of the next",
                  Is(d, null, "unclassified"), Got(d));
        }

        // ---- the fence and the leave in flight ---------------------------------------------

        private static void FenceCases(SelfTestResult r)
        {
            var t = RoomExitLeaveRule.LeaveTable.Team2v2;
            var d = RoomExitLeaveRule.Decide(t, null, false, false, true, false);
            Check(r, "2v2 fence: the reporter after the series completed (its id cleared) sends nothing",
                  Is(d, null, "no fence"), Got(d));
            d = RoomExitLeaveRule.Decide(t, "", false, false, true, false);
            Check(r, "2v2 fence: a spectator (no series id ever adopted) sends nothing",
                  Is(d, null, "no fence"), Got(d));
            d = RoomExitLeaveRule.Decide(t, Fence, true, false, true, false);
            Check(r, "2v2 fence: a leave in flight (the stall watchdog's abandon call or the menu's leave) is not sent twice",
                  Is(d, null, "in flight"), Got(d));
        }

        // ---- the table's shape and the log line ------------------------------------------

        private static void ShapeCases(SelfTestResult r)
        {
            var t = RoomExitLeaveRule.LeaveTable.Team2v2;
            Check(r, "2v2 shape: the team table sends the untagged leave in its one cell and nothing in the other three",
                  t.ConfirmedNoBattle == "" && t.ConfirmedBattle == null && t.TransportBattle == null && t.TransportNoBattle == null,
                  "confirmed battle=" + Shown(t.ConfirmedBattle) + " confirmed no battle=" + Shown(t.ConfirmedNoBattle)
                  + " transport=" + Shown(t.TransportBattle) + "/" + Shown(t.TransportNoBattle));

            var sent = RoomExitLeaveRule.Decide(t, Fence, false, false, true, false);
            var none = RoomExitLeaveRule.Decide(t, Fence, false, true, true, false);
            string l1 = RoomExitLeaveRule.LogLine("2v2-EXIT", sent);
            string l2 = RoomExitLeaveRule.LogLine("2v2-EXIT", none);
            Check(r, "2v2 log: the line names the cause sent or none, the phase and why, and no id",
                  l1 == "[2v2-EXIT] leave cause=\"\" phase=no battle yet why=confirmed"
                  && l2 == "[2v2-EXIT] leave cause=none phase=battle started why=confirmed"
                  && l1.IndexOf(Fence, StringComparison.Ordinal) < 0,
                  l1 + " / " + l2);
        }

        private static void Check(SelfTestResult r, string name, bool ok, string got)
        {
            if (ok) r.Passed++; else r.Failed++;
            r.Report.Append(ok ? "PASS" : "FAIL").Append(" | case=").Append(name)
                    .Append(" | got=").Append(got ?? "(null)").Append('\n');
        }
    }
}
