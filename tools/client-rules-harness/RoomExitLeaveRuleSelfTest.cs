using System;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>OVT-LEAVE-1: the room-exit leave rule (RoomExitLeaveRule.cs), executed
    /// by the client harness as suite "roomexitleave". The 32 combinations of the
    /// rule's five inputs with the 1v2 table are written out below as the expected
    /// column, row by row, and not derived from the rule; then the room facts'
    /// lifecycle (RoomExitMarks) and the flows the bar names. Every case prints what
    /// it measured in got=.</summary>
    internal static class RoomExitLeaveRuleCases
    {
        internal sealed class SelfTestResult
        {
            internal int Passed;
            internal int Failed;
            internal readonly StringBuilder Report = new StringBuilder();
        }

        private const string Fence = "series-under-test";
        private const string Room = "ovt_room-under-test";
        private const string OtherRoom = "ovt_another-room";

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
            new object[] { true,  false, true,  true,  false, "in_room_exit", "confirmed" },
            new object[] { true,  false, true,  true,  true,  "in_room_exit", "confirmed" },
        };

        internal static SelfTestResult SelfTest()
        {
            var r = new SelfTestResult();
            TableCases(r);
            MarkCases(r);
            FlowCases(r);
            FenceCases(r);
            ShapeCases(r);
            return r;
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

        // ---- T1: every combination of the inputs, the expected column written out ----

        private static void TableCases(SelfTestResult r)
        {
            int seen = 0;
            foreach (var row in Table)
            {
                bool fence = (bool)row[0], flight = (bool)row[1], battle = (bool)row[2], confirmed = (bool)row[3], transport = (bool)row[4];
                string cause = (string)row[5], why = (string)row[6];
                var d = RoomExitLeaveRule.Decide(RoomExitLeaveRule.LeaveTable.Ovt1v2,
                    fence ? Fence : null, flight, battle, confirmed, transport);
                string name = "1v2 table: fence=" + (fence ? "set" : "empty") + " in flight=" + YN(flight)
                    + " battle=" + YN(battle) + " confirmed=" + YN(confirmed) + " transport=" + YN(transport)
                    + " -> " + Shown(cause) + " (" + why + ")";
                string wantPhase = battle ? RoomExitLeaveRule.PhaseBattle : RoomExitLeaveRule.PhaseNoBattle;
                Check(r, name, Is(d, cause, why) && d.Phase == wantPhase, Got(d));
                seen++;
            }
            // the table has every combination once: 2^5 rows, no row twice
            var keys = new System.Collections.Generic.HashSet<string>();
            foreach (var row in Table)
                keys.Add(string.Concat((bool)row[0] ? 1 : 0, (bool)row[1] ? 1 : 0, (bool)row[2] ? 1 : 0, (bool)row[3] ? 1 : 0, (bool)row[4] ? 1 : 0));
            Check(r, "1v2 table: the written table holds each of the 32 combinations of the five inputs once",
                  seen == 32 && keys.Count == 32, "rows=" + seen + " distinct=" + keys.Count);
        }

        // ---- T4 / 3a, 3b: the room facts ------------------------------------------------

        private static void MarkCases(SelfTestResult r)
        {
            bool b, c;

            var m = new RoomExitMarks("ovt_");
            m.NoteRoomJoined(Room);
            m.NoteConfirmedLeave(Room);
            m.TakeAtExit(Room, out b, out c);
            bool first = c;
            m.TakeAtExit(Room, out b, out c);
            Check(r, "marks: the confirmed leave is read once at the exit and cleared there",
                  first && !c, "first=" + YN(first) + " second=" + YN(c));

            m = new RoomExitMarks("ovt_");
            m.NoteConfirmedLeave(Room);
            m.NoteRoomJoined(OtherRoom);
            m.TakeAtExit(OtherRoom, out b, out c);
            bool afterOther = c;
            m = new RoomExitMarks("ovt_");
            m.NoteConfirmedLeave(Room);
            m.NoteRoomJoined(Room);
            m.TakeAtExit(Room, out b, out c);
            Check(r, "marks: any room join clears the confirmed leave, the same room's join too",
                  !afterOther && !c, "other room=" + YN(afterOther) + " same room=" + YN(c));

            m = new RoomExitMarks("ovt_");
            m.NoteRoomAssembled(Room);
            m.NoteRoomJoined(Room);
            m.NoteBattleStarted(Room);
            m.TakeAtExit(Room, out b, out c);
            bool battleFirst = b;
            m.TakeAtExit(Room, out b, out c);
            Check(r, "marks: the battle fact is read at the exit and kept there, for a return into the same room",
                  battleFirst && b, "first=" + YN(battleFirst) + " second=" + YN(b));

            m = new RoomExitMarks("ovt_");
            m.NoteRoomJoined(Room);
            m.NoteBattleStarted(Room);
            m.NoteRoomAssembled(OtherRoom);
            m.NoteRoomJoined(OtherRoom);
            m.TakeAtExit(OtherRoom, out b, out c);
            Check(r, "marks: a join of another room clears the battle fact of the first",
                  !b, "battle in the other room=" + YN(b));

            m = new RoomExitMarks("ovt_");
            m.NoteConfirmedLeave(Room);
            m.NoteBattleStarted(Room);
            m.TakeAtExit(OtherRoom, out b, out c);
            Check(r, "marks: an exit reads only its own room's facts",
                  !b && !c, "battle=" + YN(b) + " confirmed=" + YN(c));

            m = new RoomExitMarks("ovt_");
            m.NoteConfirmedLeave("team_room-under-test");
            m.NoteBattleStarted("team_room-under-test");
            m.TakeAtExit("team_room-under-test", out b, out c);
            Check(r, "marks: a room outside the marks' prefix is never marked",
                  !b && !c, "battle=" + YN(b) + " confirmed=" + YN(c));

            m = new RoomExitMarks("ovt_");
            m.NoteRoomJoined(Room);
            m.NoteBattleStarted(Room);
            m.TakeAtExit(Room, out b, out c);
            Check(r, "marks: an exit with no confirmed leave reads none, after a battle too",
                  b && !c, "battle=" + YN(b) + " confirmed=" + YN(c));
        }

        // ---- T3 and the flows of section 3c ---------------------------------------------

        private static RoomExitLeaveRule.Decision Exit(RoomExitMarks m, string fence, bool transport)
        {
            bool b, c;
            m.TakeAtExit(Room, out b, out c);
            return RoomExitLeaveRule.Decide(RoomExitLeaveRule.LeaveTable.Ovt1v2, fence, false, b, c, transport);
        }

        private static void FlowCases(SelfTestResult r)
        {
            // game 1 started, game 1 over (isTracking is reset by OnGameOver, which never
            // touches the marks), the picks of game 2, then the player's own exit
            var m = new RoomExitMarks("ovt_");
            m.NoteRoomAssembled(Room);
            m.NoteRoomJoined(Room);
            m.NoteBattleStarted(Room);
            m.NoteConfirmedLeave(Room);
            var d = Exit(m, Fence, false);
            Check(r, "1v2 flow: game 1 over, the picks of game 2, the player's own exit -> the in-room tag",
                  Is(d, "in_room_exit", "confirmed"), Got(d));

            m = new RoomExitMarks("ovt_");
            m.NoteRoomAssembled(Room);
            m.NoteRoomJoined(Room);
            m.NoteConfirmedLeave(Room);
            d = Exit(m, Fence, false);
            Check(r, "1v2 flow: the first picks, no battle yet, the player's own exit -> the untagged leave",
                  Is(d, "", "confirmed"), Got(d));

            m = new RoomExitMarks("ovt_");
            m.NoteRoomAssembled(Room);
            m.NoteRoomJoined(Room);
            m.NoteBattleStarted(Room);
            d = Exit(m, Fence, false);
            Check(r, "1v2 flow: a way out with no confirmed leave and no transport cause sends nothing",
                  Is(d, null, "unclassified"), Got(d));

            m = new RoomExitMarks("ovt_");
            m.NoteRoomAssembled(Room);
            m.NoteRoomJoined(Room);
            d = Exit(m, Fence, false);
            Check(r, "1v2 flow: the first picks, a way out with no confirmed leave sends nothing",
                  Is(d, null, "unclassified"), Got(d));

            m = new RoomExitMarks("ovt_");
            m.NoteRoomAssembled(Room);
            m.NoteRoomJoined(Room);
            m.NoteBattleStarted(Room);
            d = Exit(m, Fence, true);
            Check(r, "1v2 flow: a transport loss after a battle sends nothing",
                  Is(d, null, "transport"), Got(d));

            m = new RoomExitMarks("ovt_");
            m.NoteRoomAssembled(Room);
            m.NoteRoomJoined(Room);
            d = Exit(m, Fence, true);
            Check(r, "1v2 flow: a transport loss in the first picks sends nothing",
                  Is(d, null, "transport"), Got(d));

            m = new RoomExitMarks("ovt_");
            m.NoteRoomAssembled(Room);
            m.NoteRoomJoined(Room);
            m.NoteConfirmedLeave(Room);
            d = Exit(m, Fence, true);
            Check(r, "1v2 flow: a confirmed leave with a transport cause also recorded -> the confirmed cell",
                  Is(d, "", "confirmed"), Got(d));
        }

        // ---- T5: an empty fence sends nothing --------------------------------------------

        private static void FenceCases(SelfTestResult r)
        {
            var t = RoomExitLeaveRule.LeaveTable.Ovt1v2;
            var d = RoomExitLeaveRule.Decide(t, null, false, true, true, false);
            Check(r, "fence: the reporter after the series completed (its id cleared) sends nothing",
                  Is(d, null, "no fence"), Got(d));
            d = RoomExitLeaveRule.Decide(t, "", false, false, true, false);
            Check(r, "fence: a spectator (no series id ever adopted) sends nothing",
                  Is(d, null, "no fence"), Got(d));
            d = RoomExitLeaveRule.Decide(t, null, false, false, true, false);
            Check(r, "fence: a leave already answered (its response cleared the id) sends nothing",
                  Is(d, null, "no fence"), Got(d));
            d = RoomExitLeaveRule.Decide(t, Fence, true, false, true, false);
            Check(r, "fence: a leave still in flight (the stall bail's) is not sent twice",
                  Is(d, null, "in flight"), Got(d));
        }

        // ---- the table's shape, the tag and the log line ---------------------------------

        private static void ShapeCases(SelfTestResult r)
        {
            var t = RoomExitLeaveRule.LeaveTable.Ovt1v2;
            Check(r, "shape: the 1v2 table's in-room cell is TransportExit's in-room tag, inside the route's cause bound",
                  t.ConfirmedBattle == TransportExit.InRoomExitTag
                  && TransportExit.InRoomExitTag.Length <= TransportExit.MaxCauseTagLength
                  && t.ConfirmedNoBattle == "" && t.TransportBattle == null && t.TransportNoBattle == null,
                  "battle=" + Shown(t.ConfirmedBattle) + " no battle=" + Shown(t.ConfirmedNoBattle)
                  + " transport=" + Shown(t.TransportBattle) + "/" + Shown(t.TransportNoBattle));

            var other = new RoomExitLeaveRule.LeaveTable("cb", "cn", "tb", "tn");
            string seen = string.Join(",",
                RoomExitLeaveRule.Decide(other, Fence, false, true, true, false).Cause,
                RoomExitLeaveRule.Decide(other, Fence, false, false, true, false).Cause,
                RoomExitLeaveRule.Decide(other, Fence, false, true, false, true).Cause,
                RoomExitLeaveRule.Decide(other, Fence, false, false, false, true).Cause);
            Check(r, "shape: a second mode's table drives the same checks, each cell by its way out and phase",
                  seen == "cb,cn,tb,tn", seen);

            var sent = RoomExitLeaveRule.Decide(t, Fence, false, true, true, false);
            var none = RoomExitLeaveRule.Decide(t, Fence, false, false, false, true);
            var empty = RoomExitLeaveRule.Decide(t, Fence, false, false, true, false);
            string l1 = RoomExitLeaveRule.LogLine("1v2-EXIT", sent);
            string l2 = RoomExitLeaveRule.LogLine("1v2-EXIT", none);
            string l3 = RoomExitLeaveRule.LogLine("1v2-EXIT", empty);
            Check(r, "log: the line names the cause sent or none, the phase and why, and no id",
                  l1 == "[1v2-EXIT] leave cause=in_room_exit phase=battle started why=confirmed"
                  && l2 == "[1v2-EXIT] leave cause=none phase=no battle yet why=transport"
                  && l3 == "[1v2-EXIT] leave cause=\"\" phase=no battle yet why=confirmed"
                  && l1.IndexOf(Fence, StringComparison.Ordinal) < 0,
                  l1 + " / " + l2 + " / " + l3);
        }

        private static void Check(SelfTestResult r, string name, bool ok, string got)
        {
            if (ok) r.Passed++; else r.Failed++;
            r.Report.Append(ok ? "PASS" : "FAIL").Append(" | case=").Append(name)
                    .Append(" | got=").Append(got ?? "(null)").Append('\n');
        }
    }
}
