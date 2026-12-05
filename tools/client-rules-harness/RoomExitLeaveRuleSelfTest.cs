using System;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>OVT-LEAVE-1: the room-exit leave rule (RoomExitLeaveRule.cs), executed
    /// by the client harness as suite "roomexitleave". The 32 combinations of the
    /// rule's five inputs with the 1v2 table are written out below as the expected
    /// column, row by row, and not derived from the rule; then the room facts'
    /// lifecycle (RoomExitMarks) and the flows the bar names. LEAVE-FREE adds the
    /// 2v2 table's cells with a mutant pair, the ranked 1v1 exit, the room-exit
    /// calls' answer and attempt bound, and the casual DC report's bar. Every case
    /// prints what it measured in got=.</summary>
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
            TeamCases(r);
            RankedCases(r);
            AnswerCases(r);
            CasualCases(r);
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

        // ---- LEAVE-FREE: the 2v2 table ---------------------------------------------------

        private const string TeamRoom = "team_room-under-test";
        private const string RankedRoom = "ranked_room-under-test";
        private const string RankedFence = "ranked-series-under-test";
        private const string StayerFence = "ranked-series-of-the-stayer";

        private static RoomExitLeaveRule.Decision D(RoomExitLeaveRule.LeaveTable t, string fence, bool flight,
                                                    bool battle, bool confirmed, bool transport)
        {
            return RoomExitLeaveRule.Decide(t, fence, flight, battle, confirmed, transport);
        }

        /// <summary>The claim the mutant pair is run against: a confirmed exit
        /// with no battle sends the untagged leave and not the room-exit route.</summary>
        private static bool NoBattleClaim(RoomExitLeaveRule.LeaveTable t, out string got)
        {
            var d = D(t, Fence, false, false, true, false);
            got = Got(d);
            return Is(d, "", "confirmed");
        }

        private static void TeamCases(SelfTestResult r)
        {
            var t = RoomExitLeaveRule.LeaveTable.Team2v2;
            string route = RoomExitLeaveRule.RoomExitRoute;

            var d = D(t, Fence, false, true, true, false);
            Check(r, "2v2 table: a confirmed exit after a battle -> the room-exit route",
                  Is(d, route, "confirmed") && d.Phase == RoomExitLeaveRule.PhaseBattle, Got(d));
            d = D(t, Fence, false, false, true, false);
            Check(r, "2v2 table: a confirmed exit with no battle -> the untagged leave",
                  Is(d, "", "confirmed") && d.Phase == RoomExitLeaveRule.PhaseNoBattle, Got(d));
            d = D(t, Fence, false, true, false, true);
            Check(r, "2v2 table: a transport loss after a battle sends nothing", Is(d, null, "transport"), Got(d));
            d = D(t, Fence, false, false, false, true);
            Check(r, "2v2 table: a transport loss with no battle sends nothing", Is(d, null, "transport"), Got(d));
            var e1 = D(t, null, false, true, true, false);
            var e2 = D(t, "", false, false, true, false);
            Check(r, "2v2 table: an empty fence sends nothing, in both phases",
                  Is(e1, null, "no fence") && Is(e2, null, "no fence"), Got(e1) + " / " + Got(e2));
            d = D(t, Fence, true, true, true, false);
            Check(r, "2v2 table: a team leave already in flight is not sent twice", Is(d, null, "in flight"), Got(d));
            d = D(t, Fence, false, true, false, false);
            Check(r, "2v2 table: a way out with no confirmed leave and no transport cause sends nothing",
                  Is(d, null, "unclassified"), Got(d));

            Check(r, "2v2 shape: the cells are the room-exit route, the untagged leave and nothing for transport",
                  t.ConfirmedBattle == route && t.ConfirmedNoBattle == ""
                  && t.TransportBattle == null && t.TransportNoBattle == null
                  && route.Length > 0 && route != TransportExit.InRoomExitTag,
                  "battle=" + Shown(t.ConfirmedBattle) + " no battle=" + Shown(t.ConfirmedNoBattle)
                  + " transport=" + Shown(t.TransportBattle) + "/" + Shown(t.TransportNoBattle));

            // game 1 started, the player's own confirmed exit; the marks are read
            // once, so a second read of the same exit sends nothing
            var m = new RoomExitMarks("team_");
            bool b, c;
            m.NoteRoomJoined(TeamRoom);
            m.NoteBattleStarted(TeamRoom);
            m.NoteConfirmedLeave(TeamRoom);
            m.TakeAtExit(TeamRoom, out b, out c);
            var first = D(t, Fence, false, b, c, false);
            m.TakeAtExit(TeamRoom, out b, out c);
            var second = D(t, Fence, false, b, c, false);
            Check(r, "2v2 flow: a battle, then the player's own exit -> the room-exit route, sent once",
                  Is(first, route, "confirmed") && !second.Send, Got(first) + " then " + Got(second));

            string l = RoomExitLeaveRule.LogLine("2v2-EXIT", first);
            Check(r, "2v2 log: the line names the room-exit route, the phase and why, and no id",
                  l == "[2v2-EXIT] leave cause=room-exit phase=battle started why=confirmed"
                  && l.IndexOf(Fence, StringComparison.Ordinal) < 0, l);

            // the mutant pair: the claim on the real table, on a mutant that routes
            // the no-battle cell to the room-exit route (must go red), and on a
            // control holding the same cells as the real table (must stay green)
            string g;
            bool real = NoBattleClaim(RoomExitLeaveRule.LeaveTable.Team2v2, out g);
            Check(r, "2v2 M1 a confirmed exit with no battle sends the untagged leave, never the room-exit route", real, g);
            bool mut = NoBattleClaim(new RoomExitLeaveRule.LeaveTable(route, route, null, null), out g);
            Check(r, "2v2 M1 mutation reds (the no-battle cell routed to the room-exit route)", !mut,
                  (mut ? "STAYED GREEN " : "red as required ") + g);
            bool ctl = NoBattleClaim(new RoomExitLeaveRule.LeaveTable(route, "", null, null), out g);
            Check(r, "2v2 M1 control stays green (the same cells written out by hand)", ctl, g);
        }

        // ---- LEAVE-FREE: the ranked 1v1 exit ---------------------------------------------

        private static void RankedCases(SelfTestResult r)
        {
            var t = RoomExitLeaveRule.LeaveTable.Ranked1v1;
            string route = RoomExitLeaveRule.RoomExitRoute;
            bool b, c;
            string f;

            // the leaver: a battle, its own confirmed exit with the series id
            // captured at the leave; read once
            var m = new RoomExitMarks("ranked_");
            m.NoteRoomJoined(RankedRoom);
            m.NoteBattleStarted(RankedRoom);
            m.NoteConfirmedLeave(RankedRoom, RankedFence);
            m.TakeAtExit(RankedRoom, out b, out c, out f);
            string firstFence = f;
            var first = D(t, f, false, b, c, false);
            m.TakeAtExit(RankedRoom, out b, out c, out f);
            var second = D(t, f, false, b, c, false);
            Check(r, "ranked: the leaver's confirmed exit sends the ranked room-exit once, with the series id taken at the leave",
                  Is(first, route, "confirmed") && firstFence == RankedFence && !second.Send && f == null,
                  Got(first) + " fence=" + (firstFence ?? "(none)") + " then " + Got(second));

            // the stayer: the other seat left, then this seat's own confirmed exit
            m = new RoomExitMarks("ranked_");
            m.NoteRoomJoined(RankedRoom);
            m.NoteConfirmedLeave(RankedRoom, StayerFence);
            m.TakeAtExit(RankedRoom, out b, out c, out f);
            var stayer = D(t, f, false, b, c, false);
            Check(r, "ranked: the stayer's own confirmed exit after the other seat left sends it too, with its series id",
                  Is(stayer, route, "confirmed") && f == StayerFence, Got(stayer) + " fence=" + (f ?? "(none)"));

            m = new RoomExitMarks("ranked_");
            m.NoteRoomJoined(RankedRoom);
            m.NoteBattleStarted(RankedRoom);
            m.TakeAtExit(RankedRoom, out b, out c, out f);
            var plain = D(t, f, false, b, c, false);
            var lost = D(t, f, false, b, c, true);
            Check(r, "ranked: an exit with no confirmed leave sends nothing, a transport loss too",
                  !plain.Send && !lost.Send, Got(plain) + " / " + Got(lost));

            m = new RoomExitMarks("ranked_");
            m.NoteRoomJoined(RankedRoom);
            m.NoteConfirmedLeave(RankedRoom, null);
            m.TakeAtExit(RankedRoom, out b, out c, out f);
            var none = D(t, f, false, b, c, false);
            Check(r, "ranked: a confirmed leave with no live series id sends nothing",
                  Is(none, null, "no fence"), Got(none));

            Check(r, "ranked shape: both confirmed cells are the room-exit route, both transport cells nothing",
                  t.ConfirmedBattle == route && t.ConfirmedNoBattle == route
                  && t.TransportBattle == null && t.TransportNoBattle == null,
                  "battle=" + Shown(t.ConfirmedBattle) + " no battle=" + Shown(t.ConfirmedNoBattle)
                  + " transport=" + Shown(t.TransportBattle) + "/" + Shown(t.TransportNoBattle));

            m = new RoomExitMarks("ranked_");
            m.NoteConfirmedLeave(RankedRoom, RankedFence);
            m.NoteRoomJoined(RankedRoom);
            m.TakeAtExit(RankedRoom, out b, out c, out f);
            Check(r, "marks: a join clears the captured series id with the confirmed leave",
                  !c && f == null, "confirmed=" + YN(c) + " fence=" + (f ?? "(none)"));

            bool teamOwn = RoomExitMarks.Team2v2.Covers(TeamRoom), teamOther = RoomExitMarks.Team2v2.Covers(RankedRoom) || RoomExitMarks.Team2v2.Covers(Room);
            bool rankedOwn = RoomExitMarks.Ranked1v1.Covers(RankedRoom), rankedOther = RoomExitMarks.Ranked1v1.Covers(TeamRoom) || RoomExitMarks.Ranked1v1.Covers(Room);
            Check(r, "marks: the 2v2 and ranked marks cover their own rooms alone",
                  teamOwn && !teamOther && rankedOwn && !rankedOther,
                  "team own=" + YN(teamOwn) + " other=" + YN(teamOther) + " ranked own=" + YN(rankedOwn) + " other=" + YN(rankedOther));
        }

        // ---- LEAVE-FREE: the room-exit calls' answers ------------------------------------

        /// <summary>The attempts the send loop makes (ApiClient's
        /// PostRequestWithRetryAnswered with the room-exit bound and stop rule)
        /// for the statuses the server answers in turn; 0 is no answer.</summary>
        private static int Attempts(params long[] statuses)
        {
            int n = 0;
            for (int attempt = 1; attempt <= RoomExitLeaveRule.RoomExitMaxAttempts && attempt <= statuses.Length; attempt++)
            {
                n++;
                long s = statuses[attempt - 1];
                if (s >= 200 && s < 300) break;
                if (!RoomExitLeaveRule.RoomExitRetries(s)) break;
            }
            return n;
        }

        private static void AnswerCases(SelfTestResult r)
        {
            string team = RoomExitLeaveRule.RoomExitAnswerLine("2v2-EXIT", false, 404);
            string ranked = RoomExitLeaveRule.RoomExitAnswerLine("1v1-EXIT", false, 404);
            int sends = Attempts(404, 200, 200);
            Check(r, "room-exit answer: an old server's 404 is logged, not sent again and shows nothing (2v2 and ranked)",
                  !RoomExitLeaveRule.RoomExitRetries(404) && sends == 1
                  && team.StartsWith("[2v2-EXIT] ", StringComparison.Ordinal) && team.Contains("404") && team.Contains("nothing shown")
                  && ranked.StartsWith("[1v1-EXIT] ", StringComparison.Ordinal) && ranked.Contains("404") && ranked.Contains("nothing shown")
                  && team.IndexOf("minute", StringComparison.OrdinalIgnoreCase) < 0,
                  "sends=" + sends + " / " + team + " / " + ranked);

            int net = Attempts(0, 0, 0, 0, 0), five = Attempts(503, 502, 500, 503);
            Check(r, "room-exit retry: one send and at most two retries on a network error or a 5xx",
                  RoomExitLeaveRule.RoomExitMaxAttempts == 3 && net == 3 && five == 3,
                  "bound=" + RoomExitLeaveRule.RoomExitMaxAttempts + " network=" + net + " 5xx=" + five);

            var four = new StringBuilder();
            bool allOnce = true;
            foreach (long s in new long[] { 400, 401, 403, 404, 409, 422 })
            {
                int n = Attempts(s, s, s);
                if (n != 1) allOnce = false;
                four.Append(s).Append('=').Append(n).Append(' ');
            }
            Check(r, "room-exit retry: a 4xx is never sent again", allOnce, four.ToString().Trim());

            int late = Attempts(0, 200, 200), once = Attempts(200, 200);
            string ok = RoomExitLeaveRule.RoomExitAnswerLine("2v2-EXIT", true, 200);
            Check(r, "room-exit retry: a 2xx ends the sends, and its line names no id",
                  late == 2 && once == 1 && ok.StartsWith("[2v2-EXIT] ", StringComparison.Ordinal)
                  && ok.IndexOf(Fence, StringComparison.Ordinal) < 0,
                  "after a network error=" + late + " first=" + once + " / " + ok);
        }

        // ---- LEAVE-FREE: the casual DC report's bar ---------------------------------------

        private static void CasualCases(SelfTestResult r)
        {
            bool two = RoomExitLeaveRule.MeaningfulPlay(2, 0);
            string q = RoomExitLeaveRule.CasualDcPlayQuery(2, 0);
            Check(r, "casual gate: 2 half points and no round sends, and the query carries pts and rounds",
                  two && q == "&pts=2&rounds=0", "sends=" + YN(two) + " query=" + q);

            bool r0 = RoomExitLeaveRule.MeaningfulPlay(0, 1), r1 = RoomExitLeaveRule.MeaningfulPlay(1, 1);
            Check(r, "casual gate: a full round won with under 2 half points sends",
                  r0 && r1, "pts0=" + YN(r0) + " pts1=" + YN(r1));

            bool b0 = RoomExitLeaveRule.MeaningfulPlay(0, 0), b1 = RoomExitLeaveRule.MeaningfulPlay(1, 0);
            Check(r, "casual gate: below the bar (0 or 1 half point, no round) sends nothing",
                  !b0 && !b1, "pts0=" + YN(b0) + " pts1=" + YN(b1));

            bool four = RoomExitLeaveRule.MeaningfulPlay(0, 4) && RoomExitLeaveRule.MeaningfulPlay(1, 4);
            string q4 = RoomExitLeaveRule.CasualDcPlayQuery(1, 4);
            Check(r, "casual gate: the 4-0 game sends", four && q4 == "&pts=1&rounds=4",
                  "sends=" + YN(four) + " query=" + q4);
        }

        private static void Check(SelfTestResult r, string name, bool ok, string got)
        {
            if (ok) r.Passed++; else r.Failed++;
            r.Report.Append(ok ? "PASS" : "FAIL").Append(" | case=").Append(name)
                    .Append(" | got=").Append(got ?? "(null)").Append('\n');
        }
    }
}
