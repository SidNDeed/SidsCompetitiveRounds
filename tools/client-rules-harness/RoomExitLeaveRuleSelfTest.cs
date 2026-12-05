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
            RecordCases(r);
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

            // ROUND-T2 R1: another room's landing leaves a confirmed departure to
            // that room's own exit; the confirmed room's own landing clears it
            m = new RoomExitMarks("ovt_");
            m.NoteConfirmedLeave(Room);
            m.NoteRoomJoined(OtherRoom);
            m.TakeAtExit(OtherRoom, out b, out c);
            bool atOther = c;
            m.TakeAtExit(Room, out b, out c);
            bool atOwn = c;
            m = new RoomExitMarks("ovt_");
            m.NoteConfirmedLeave(Room);
            m.NoteRoomJoined(Room);
            m.TakeAtExit(Room, out b, out c);
            Check(r, "marks: the same room's join clears the confirmed leave; another room's join leaves it to that room's own exit",
                  !atOther && atOwn && !c, "other room's exit=" + YN(atOther) + " own exit after it=" + YN(atOwn) + " same room=" + YN(c));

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

        /// <summary>ROUND-T2 R2: the 2v2 battle flow, from a room this seat's
        /// poll assembled (its landing marks no battle), through the production
        /// exit (PlanExit). `feed` false stands for the battle feed removed;
        /// `feedAfterLeave` gives the same feed after the confirmed leave.</summary>
        private static bool BattleFlowClaim(bool feed, bool feedAfterLeave, out string got)
        {
            var t = RoomExitLeaveRule.LeaveTable.Team2v2;
            var m = new RoomExitMarks("team_");
            m.BindSeries(TeamRoom, Fence);
            m.NoteRoomAssembled(TeamRoom);
            m.NoteRoomJoined(TeamRoom);
            bool unmarked = !m.BattleStartedIn(TeamRoom);
            if (feed && !feedAfterLeave) m.NoteBattleStarted(TeamRoom);
            m.NoteConfirmedLeave(TeamRoom);
            if (feed && feedAfterLeave) m.NoteBattleStarted(TeamRoom);
            var first = RoomExitLeaveRule.PlanExit(t, m, TeamRoom, 0f, false);
            var second = RoomExitLeaveRule.PlanExit(t, m, TeamRoom, 0f, false);
            got = "landing marked no battle=" + YN(unmarked) + " " + Got(first.Leave) + " fence=" + (first.Fence ?? "(none)")
                  + " then " + Got(second.Leave);
            return unmarked && Is(first.Leave, RoomExitLeaveRule.RoomExitRoute, "confirmed") && first.Fence == Fence
                   && !second.Leave.Send;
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

            // ROUND-T2 R2: game 1 started in a room this seat's poll assembled,
            // whose landing marks no battle; the player's own confirmed exit; the
            // marks are read once, so a second read of the same exit sends nothing
            string g;
            var first = D(t, Fence, false, true, true, false);
            bool flow = BattleFlowClaim(true, false, out g);
            Check(r, "2v2 flow: a battle, then the player's own exit -> the room-exit route, sent once", flow, g);
            bool noFeed = BattleFlowClaim(false, false, out g);
            Check(r, "2v2 flow mutation reds (the battle feed removed: the assembled room's exit sends the untagged leave)",
                  !noFeed, (noFeed ? "STAYED GREEN " : "red as required ") + g);
            bool late = BattleFlowClaim(true, true, out g);
            Check(r, "2v2 flow control stays green (the battle fed after the confirmed leave)", late, g);

            string l = RoomExitLeaveRule.LogLine("2v2-EXIT", first);
            Check(r, "2v2 log: the line names the room-exit route, the phase and why, and no id",
                  l == "[2v2-EXIT] leave cause=room-exit phase=battle started why=confirmed"
                  && l.IndexOf(Fence, StringComparison.Ordinal) < 0, l);

            // the mutant pair: the claim on the real table, on a mutant that routes
            // the no-battle cell to the room-exit route (must go red), and on a
            // control holding the same cells as the real table (must stay green)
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

            // the leaver: the binding's series on the room's record (ROUND-T2 R1),
            // a battle, its own confirmed exit; read once
            var m = new RoomExitMarks("ranked_");
            m.BindSeries(RankedRoom, RankedFence);
            m.NoteRoomJoined(RankedRoom);
            m.NoteBattleStarted(RankedRoom);
            m.NoteConfirmedLeave(RankedRoom);
            var p1 = RoomExitLeaveRule.PlanExit(t, m, RankedRoom, 0f, false);
            var p2 = RoomExitLeaveRule.PlanExit(t, m, RankedRoom, 0f, false);
            Check(r, "ranked: the leaver's confirmed exit sends the ranked room-exit once, naming the room's own series",
                  Is(p1.Leave, route, "confirmed") && p1.Fence == RankedFence && !p2.Leave.Send,
                  Got(p1.Leave) + " fence=" + (p1.Fence ?? "(none)") + " then " + Got(p2.Leave));

            // the stayer: the other seat left, then this seat's own confirmed exit
            m = new RoomExitMarks("ranked_");
            m.BindSeries(RankedRoom, StayerFence);
            m.NoteRoomJoined(RankedRoom);
            m.NoteConfirmedLeave(RankedRoom);
            var stayer = RoomExitLeaveRule.PlanExit(t, m, RankedRoom, 0f, false);
            Check(r, "ranked: the stayer's own confirmed exit after the other seat left sends it too, with its series id",
                  Is(stayer.Leave, route, "confirmed") && stayer.Fence == StayerFence,
                  Got(stayer.Leave) + " fence=" + (stayer.Fence ?? "(none)"));

            m = new RoomExitMarks("ranked_");
            m.BindSeries(RankedRoom, RankedFence);
            m.NoteRoomJoined(RankedRoom);
            m.NoteBattleStarted(RankedRoom);
            var plain = RoomExitLeaveRule.PlanExit(t, m, RankedRoom, 0f, false);
            var lost = RoomExitLeaveRule.PlanExit(t, m, RankedRoom, 0f, true);
            Check(r, "ranked: an exit with no confirmed leave sends nothing, a transport loss too",
                  !plain.Leave.Send && !lost.Leave.Send, Got(plain.Leave) + " / " + Got(lost.Leave));

            m = new RoomExitMarks("ranked_");
            m.NoteRoomJoined(RankedRoom);
            m.NoteConfirmedLeave(RankedRoom);
            var none = RoomExitLeaveRule.PlanExit(t, m, RankedRoom, 0f, false);
            Check(r, "ranked: a confirmed leave in a room with no series on its record sends nothing",
                  Is(none.Leave, null, "no fence"), Got(none.Leave));

            Check(r, "ranked shape: both confirmed cells are the room-exit route, both transport cells nothing",
                  t.ConfirmedBattle == route && t.ConfirmedNoBattle == route
                  && t.TransportBattle == null && t.TransportNoBattle == null,
                  "battle=" + Shown(t.ConfirmedBattle) + " no battle=" + Shown(t.ConfirmedNoBattle)
                  + " transport=" + Shown(t.TransportBattle) + "/" + Shown(t.TransportNoBattle));

            m = new RoomExitMarks("ranked_");
            m.BindSeries(RankedRoom, RankedFence);
            m.NoteConfirmedLeave(RankedRoom);
            m.NoteRoomJoined(RankedRoom);
            bool keptSame = m.SeriesOf(RankedRoom) == RankedFence;
            var afterJoin = RoomExitLeaveRule.PlanExit(t, m, RankedRoom, 0f, false);
            m.NoteRoomJoined("ranked_another-room");
            bool endedOther = m.SeriesOf(RankedRoom) == null;
            Check(r, "record: a landing clears the confirmed leave; the same room keeps its series, another room's landing ends it",
                  !afterJoin.Leave.Send && keptSame && endedOther,
                  Got(afterJoin.Leave) + " kept=" + YN(keptSame) + " ended=" + YN(endedOther));

            bool teamOwn = RoomExitMarks.Team2v2.Covers(TeamRoom), teamOther = RoomExitMarks.Team2v2.Covers(RankedRoom) || RoomExitMarks.Team2v2.Covers(Room);
            bool rankedOwn = RoomExitMarks.Ranked1v1.Covers(RankedRoom), rankedOther = RoomExitMarks.Ranked1v1.Covers(TeamRoom) || RoomExitMarks.Ranked1v1.Covers(Room);
            Check(r, "marks: the 2v2 and ranked marks cover their own rooms alone",
                  teamOwn && !teamOther && rankedOwn && !rankedOther,
                  "team own=" + YN(teamOwn) + " other=" + YN(teamOther) + " ranked own=" + YN(rankedOwn) + " other=" + YN(rankedOther));
        }

        // ---- ROUND-T2 R1: the room-bound exit record -----------------------------------
        // Each route runs through the production record (RoomExitMarks) and the
        // production exit (RoomExitLeaveRule.PlanExit). Its mutant feeds the
        // record what the process-wide value held (the next series over this
        // room's, the binding's end, no readmission write, one marker for every
        // room); its control feeds the same steps in another order.

        private const string TeamA = "team_room-a-under-test";
        private const string TeamB = "team_room-b-under-test";
        private const string SeriesA = "series-a-under-test";
        private const string SeriesB = "series-b-under-test";

        private static RoomLandingRecord Landings(Func<string> read, Action<string> write)
        {
            return new RoomLandingRecord(read, write, () => new DateTime(2026, 12, 5, 12, 0, 0, DateTimeKind.Utc), line => { });
        }

        /// <summary>M1: in completed room A a queue match stages B. `crossBind`
        /// writes B's series over A's record (the process-wide id);
        /// `stageAfterLeave` stages B after A's confirmed leave; `unguarded`
        /// clears the belief by the confirmed cell alone. The belief is B's
        /// series (staged from inside A): A's exit keeps it.</summary>
        private static bool M1Claim(bool crossBind, bool stageAfterLeave, out string got)
        {
            return M1Claim(crossBind, stageAfterLeave, false, out got);
        }

        private static bool M1Claim(bool crossBind, bool stageAfterLeave, bool unguarded, out string got)
        {
            var t = RoomExitLeaveRule.LeaveTable.Team2v2;
            var m = new RoomExitMarks("team_");
            m.BindSeries(TeamA, SeriesA);
            m.NoteRoomAssembled(TeamA);
            m.NoteRoomJoined(TeamA);
            m.NoteBattleStarted(TeamA);
            if (!stageAfterLeave) m.BindSeries(crossBind ? TeamA : TeamB, SeriesB);
            m.NoteConfirmedLeave(TeamA);
            if (stageAfterLeave) m.BindSeries(crossBind ? TeamA : TeamB, SeriesB);
            // A's series completes: the completion writes nothing to the record
            var a = RoomExitLeaveRule.PlanExit(t, m, TeamA, 0f, false);
            string belief = SeriesB;
            bool cleared = unguarded ? RoomExitLeaveRule.ClearsBelief(a.Leave) : RoomExitLeaveRule.ClearsBelief(a.Leave, belief, a.Fence);
            bool ownCleared = RoomExitLeaveRule.ClearsBelief(a.Leave, SeriesA, a.Fence);
            m.NoteRoomJoined(TeamB);
            bool bWaits = m.SeriesOf(TeamB) == SeriesB, aEnded = m.SeriesOf(TeamA) == null;
            got = Got(a.Leave) + " fence=" + (a.Fence ?? "(none)") + " B's belief cleared=" + YN(cleared)
                  + " A's own cleared=" + YN(ownCleared) + " B's record=" + YN(bWaits) + " A ended=" + YN(aEnded);
            return Is(a.Leave, RoomExitLeaveRule.RoomExitRoute, "confirmed") && a.Fence == SeriesA && !cleared && ownCleared
                   && bWaits && aEnded;
        }

        /// <summary>M2: a ranked game's report ends the binding before the next
        /// preflight. `reportEndsRecord` ends the room's record with it (the
        /// process-wide binding); `republish` has the next preflight publish
        /// the same series first.</summary>
        private static bool M2Claim(bool reportEndsRecord, bool republish, out string got)
        {
            var t = RoomExitLeaveRule.LeaveTable.Ranked1v1;
            var m = new RoomExitMarks("ranked_");
            m.BindSeries(RankedRoom, RankedFence);   // the queue's both_ready publish
            m.NoteRoomJoined(RankedRoom);
            m.BindSeries(RankedRoom, RankedFence);   // game 1's preflight, inside the room
            m.NoteBattleStarted(RankedRoom);
            if (reportEndsRecord) m.NoteLeaveEnded(RankedFence);
            if (republish) m.BindSeries(RankedRoom, RankedFence);
            m.NoteConfirmedLeave(RankedRoom);
            var p = RoomExitLeaveRule.PlanExit(t, m, RankedRoom, 0f, false);
            got = Got(p.Leave) + " fence=" + (p.Fence ?? "(none)");
            return Is(p.Leave, RoomExitLeaveRule.RoomExitRoute, "confirmed") && p.Fence == RankedFence;
        }

        /// <summary>M3, 2v2: a battle, a transport loss, the process ends; the
        /// relaunched process (new marks over the same landing record) is
        /// readmitted into the room. `stageWrites` false: the readmission writes
        /// no record (it set only the hold pin); `stageAfterLanding` writes it
        /// after the landing.</summary>
        private static bool M3Claim(bool stageWrites, bool stageAfterLanding, out string got)
        {
            var t = RoomExitLeaveRule.LeaveTable.Team2v2;
            string text = null;
            var m = new RoomExitMarks("team_", Landings(() => text, s => text = s));
            m.BindSeries(TeamA, SeriesA);
            m.NoteRoomAssembled(TeamA);
            m.NoteRoomJoined(TeamA);
            m.NoteBattleStarted(TeamA);
            var lost = RoomExitLeaveRule.PlanExit(t, m, TeamA, 0f, true);
            var relaunched = new RoomExitMarks("team_", Landings(() => text, s => text = s));
            if (stageWrites && !stageAfterLanding) relaunched.BindSeries(TeamA, SeriesA);
            relaunched.NoteRoomJoined(TeamA);
            if (stageWrites && stageAfterLanding) relaunched.BindSeries(TeamA, SeriesA);
            relaunched.NoteConfirmedLeave(TeamA);
            var p = RoomExitLeaveRule.PlanExit(t, relaunched, TeamA, 0f, false);
            got = "loss " + Got(lost.Leave) + "; after the return " + Got(p.Leave) + " fence=" + (p.Fence ?? "(none)");
            return !lost.Leave.Send && Is(p.Leave, RoomExitLeaveRule.RoomExitRoute, "confirmed") && p.Fence == SeriesA;
        }

        /// <summary>M3, 1v2: a battle, a transport loss, a return by the hold
        /// claim in the same process. `endAtLoss` ends the record at the
        /// transport exit (the process-wide id, cleared at every 1v2 exit);
        /// `stageWrites` is the return's write.</summary>
        private static bool M3OvtClaim(bool endAtLoss, bool stageWrites, out string got)
        {
            var t = RoomExitLeaveRule.LeaveTable.Ovt1v2;
            var m = new RoomExitMarks("ovt_");
            m.BindSeries(Room, Fence);
            m.NoteRoomAssembled(Room);
            m.NoteRoomJoined(Room);
            m.NoteBattleStarted(Room);
            var lost = RoomExitLeaveRule.PlanExit(t, m, Room, 0f, true);
            if (endAtLoss) m.NoteLeaveEnded(Fence);
            if (stageWrites) m.BindSeries(Room, Fence);
            m.NoteRoomJoined(Room);
            m.NoteConfirmedLeave(Room);
            var p = RoomExitLeaveRule.PlanExit(t, m, Room, 0f, false);
            got = "loss " + Got(lost.Leave) + "; after the return " + Got(p.Leave) + " fence=" + (p.Fence ?? "(none)");
            return !lost.Leave.Send && Is(p.Leave, "in_room_exit", "confirmed") && p.Fence == Fence;
        }

        /// <summary>M4: A's untagged leave is in flight (its answer pending)
        /// and the player joins B. `oneMarker` stands for a marker not keyed by
        /// room (A's in-flight leave read at B's exit); `answerFirst` has A's
        /// answer come before B's exit.</summary>
        private static bool M4Claim(bool oneMarker, bool answerFirst, out string got)
        {
            var t = RoomExitLeaveRule.LeaveTable.Team2v2;
            var m = new RoomExitMarks("team_");
            m.BindSeries(TeamA, SeriesA);
            m.NoteRoomAssembled(TeamA);
            m.NoteRoomJoined(TeamA);
            m.NoteConfirmedLeave(TeamA);
            var a = RoomExitLeaveRule.PlanExit(t, m, TeamA, 10f, false);
            m.NoteLeaveSent(SeriesA, 10f);            // TeamRoomExitLeave notes itself on A's record
            m.BindSeries(TeamB, SeriesB);
            m.NoteRoomAssembled(TeamB);
            m.NoteRoomJoined(TeamB);
            if (oneMarker) m.NoteLeaveSent(SeriesB, 10f);
            if (answerFirst) m.NoteLeaveEnded(SeriesA);
            m.NoteConfirmedLeave(TeamB);
            var b = RoomExitLeaveRule.PlanExit(t, m, TeamB, 12f, false);
            got = "A " + Got(a.Leave) + " fence=" + (a.Fence ?? "(none)") + "; B " + Got(b.Leave) + " fence=" + (b.Fence ?? "(none)");
            return Is(a.Leave, "", "confirmed") && a.Fence == SeriesA && Is(b.Leave, "", "confirmed") && b.Fence == SeriesB;
        }

        /// <summary>Addition 2: process 1 sends A's leave at its clock 30 s and
        /// ends; process 2 starts its clock at 0, is readmitted into A, a
        /// battle, a confirmed exit at its clock 40 s. `carried` gives process
        /// 2 the stored marker at its old reading; `expired` lets the old
        /// marker pass the bound in process 1 first.</summary>
        private static bool RelaunchClaim(bool carried, out string got, bool expired = false)
        {
            var t = RoomExitLeaveRule.LeaveTable.Team2v2;
            string text = null;
            var p1 = new RoomExitMarks("team_", Landings(() => text, s => text = s));
            p1.BindSeries(TeamA, SeriesA);
            p1.NoteRoomAssembled(TeamA);
            p1.NoteRoomJoined(TeamA);
            p1.NoteLeaveSent(SeriesA, 30f);
            bool heldBefore = p1.LeaveInFlight(TeamA, expired ? 30f + RoomExitMarks.LeaveInFlightBound : 31f);
            var p2 = new RoomExitMarks("team_", Landings(() => text, s => text = s));
            p2.BindSeries(TeamA, SeriesA);
            if (carried) p2.NoteLeaveSent(SeriesA, 30f);
            p2.NoteRoomJoined(TeamA);
            p2.NoteBattleStarted(TeamA);
            p2.NoteConfirmedLeave(TeamA);
            var p = RoomExitLeaveRule.PlanExit(t, p2, TeamA, 40f, false);
            got = "old process held=" + YN(heldBefore) + "; " + Got(p.Leave) + " fence=" + (p.Fence ?? "(none)");
            return heldBefore != expired && Is(p.Leave, RoomExitLeaveRule.RoomExitRoute, "confirmed") && p.Fence == SeriesA;
        }

        /// <summary>Addition 3: A (a battle, confirmed), then B's landing noted
        /// before A's exit is planned. `clearAtLanding` stands for the landing
        /// clearing the confirmed room; `usualOrder` plans A's exit first.</summary>
        private static bool PendingClaim(bool clearAtLanding, out string got, bool usualOrder = false)
        {
            var t = RoomExitLeaveRule.LeaveTable.Team2v2;
            var m = new RoomExitMarks("team_");
            m.BindSeries(TeamA, SeriesA);
            m.NoteRoomAssembled(TeamA);
            m.NoteRoomJoined(TeamA);
            m.NoteBattleStarted(TeamA);
            m.NoteConfirmedLeave(TeamA);
            var a = default(RoomExitLeaveRule.ExitPlan);
            if (usualOrder) a = RoomExitLeaveRule.PlanExit(t, m, TeamA, 0f, false);
            m.BindSeries(TeamB, SeriesB);
            if (clearAtLanding) m.NoteRoomJoined(TeamA);   // the old rule: the landing clears the mark
            m.NoteRoomAssembled(TeamB);
            m.NoteRoomJoined(TeamB);
            if (!usualOrder) a = RoomExitLeaveRule.PlanExit(t, m, TeamA, 0f, false);
            bool bKept = m.SeriesOf(TeamB) == SeriesB;
            got = Got(a.Leave) + " fence=" + (a.Fence ?? "(none)") + " B's record=" + YN(bKept);
            return Is(a.Leave, RoomExitLeaveRule.RoomExitRoute, "confirmed") && a.Fence == SeriesA && bKept;
        }

        private static void Triple(SelfTestResult r, string name, bool real, bool mutant, bool control,
                                   string gReal, string gMutant, string gControl, string mutantName, string controlName)
        {
            Check(r, name, real, gReal);
            Check(r, name.Substring(0, name.IndexOf(':')) + " mutation reds (" + mutantName + ")", !mutant,
                  (mutant ? "STAYED GREEN " : "red as required ") + gMutant);
            Check(r, name.Substring(0, name.IndexOf(':')) + " control stays green (" + controlName + ")", control, gControl);
        }

        private static void RecordCases(SelfTestResult r)
        {
            string g1, g2, g3;
            bool real = M1Claim(false, false, out g1), mut = M1Claim(true, false, out g2), ctl = M1Claim(false, true, out g3);
            Triple(r, "record M1: in room A a match stages B; A's confirmed exit names A's series, B's record waits for B",
                   real, mut, ctl, g1, g2, g3, "B's series written over A's record, as the process-wide id was",
                   "B staged after A's confirmed leave");
            bool unguarded = M1Claim(false, false, true, out g2);
            Check(r, "record M1 mutation reds (the belief cleared by the confirmed cell alone: B's staged belief lost)", !unguarded,
                  (unguarded ? "STAYED GREEN " : "red as required ") + g2);

            real = M2Claim(false, false, out g1); mut = M2Claim(true, false, out g2); ctl = M2Claim(false, true, out g3);
            Triple(r, "record M2: a report ends the ranked binding; a confirmed exit before the next preflight names the room's series",
                   real, mut, ctl, g1, g2, g3, "the report ends the room's record, as it ended the binding",
                   "the next preflight publishes the same series first");

            real = M3Claim(true, false, out g1); mut = M3Claim(false, false, out g2); ctl = M3Claim(true, true, out g3);
            Triple(r, "record M3: after a relaunch, a readmission; a confirmed exit after a battle names the admitted series (2v2)",
                   real, mut, ctl, g1, g2, g3, "the readmission writes no record, as it set only the hold pin",
                   "the readmission's record written after the landing");

            real = M3OvtClaim(false, true, out g1); mut = M3OvtClaim(true, false, out g2); ctl = M3OvtClaim(true, true, out g3);
            Triple(r, "record M3 1v2: a transport return; a confirmed exit after a battle names the admitted series",
                   real, mut, ctl, g1, g2, g3, "the transport exit ends the record and the return writes none",
                   "the transport exit ends the record and the return writes it");

            real = M4Claim(false, false, out g1); mut = M4Claim(true, false, out g2); ctl = M4Claim(false, true, out g3);
            Triple(r, "record M4: A's leave in flight, the player joins B; B's confirmed exit sends B's own call",
                   real, mut, ctl, g1, g2, g3, "one marker for every room: A's leave in flight holds B's",
                   "A's answer comes before B's exit");

            // this room's own marker holds its exit, for at most the bound; the answer ends the record
            var t = RoomExitLeaveRule.LeaveTable.Team2v2;
            var m = new RoomExitMarks("team_");
            m.BindSeries(TeamA, SeriesA);
            m.NoteRoomAssembled(TeamA);
            m.NoteRoomJoined(TeamA);
            m.NoteLeaveSent(SeriesA, 5f);             // the stall watchdog's abandon, before the restart's exit
            m.NoteConfirmedLeave(TeamA);
            var held = RoomExitLeaveRule.PlanExit(t, m, TeamA, 6f, false);
            m.NoteConfirmedLeave(TeamA);
            var past = RoomExitLeaveRule.PlanExit(t, m, TeamA, 5f + RoomExitMarks.LeaveInFlightBound, false);
            m.NoteLeaveEnded(SeriesA);
            bool ended = m.SeriesOf(TeamA) == null;
            Check(r, "record: this room's leave in flight holds its exit for at most 45 s; its answer ends the record",
                  Is(held.Leave, null, "in flight") && past.Leave.Send && ended && RoomExitMarks.LeaveInFlightBound == 45f,
                  Got(held.Leave) + " / at the bound " + Got(past.Leave) + " / ended=" + YN(ended));

            // addition 2: the marker is process memory (Time.realtimeSinceStartup), never
            // stored: a relaunch starts with no leave in flight. `carried` stands for a
            // stored marker read on the new process clock.
            bool sent = RelaunchClaim(false, out g1), carried = RelaunchClaim(true, out g2), ctlR = RelaunchClaim(false, out g3, true);
            Triple(r, "record relaunch: a leave in flight, a relaunch, a confirmed exit after a battle sends",
                   sent, carried, ctlR, g1, g2, g3, "the stored marker read on the new process clock",
                   "the old process's marker past the bound before the relaunch");

            // addition 3: the next room's landing noted before the departure's exit is planned
            sent = PendingClaim(false, out g1); carried = PendingClaim(true, out g2); ctlR = PendingClaim(false, out g3, true);
            Triple(r, "record landing first: B's landing noted before A's confirmed exit is planned; A's exit names A's series after its battle",
                   sent, carried, ctlR, g1, g2, g3, "the landing clears the confirmed room, as before",
                   "B's landing and A's exit in the usual order");

            // addition 5: a room kept by a transport exit and a readmission's room name one series
            m = new RoomExitMarks("team_");
            m.BindSeries(TeamA, SeriesA);
            m.NoteRoomAssembled(TeamA);
            m.NoteRoomJoined(TeamA);
            m.BindSeries(TeamB, SeriesA);             // the readmission's room, the same series
            m.NoteLeaveSent(SeriesA, 3f);
            bool both = m.LeaveInFlight(TeamA, 4f) && m.LeaveInFlight(TeamB, 4f);
            m.NoteLeaveEnded(SeriesA);
            bool bothEnded = m.SeriesOf(TeamA) == null && m.SeriesOf(TeamB) == null;
            Check(r, "record: a leave marks every room naming its series, and its answer ends both",
                  both && bothEnded, "both in flight=" + YN(both) + " both ended=" + YN(bothEnded));

            // a write names one room's series only; another mode's room is not covered
            m = new RoomExitMarks("team_");
            m.BindSeries(TeamA, SeriesA);
            m.BindSeries(Room, SeriesB);
            m.BindSeries(TeamA, SeriesB);             // a continuation: the same room, a new series
            Check(r, "record: a write names its own room's series; a continuation replaces it; another mode's room is not kept",
                  m.SeriesOf(TeamA) == SeriesB && m.SeriesOf(Room) == null,
                  "A=" + (m.SeriesOf(TeamA) ?? "(none)") + " other mode=" + (m.SeriesOf(Room) ?? "(none)"));
        }

        // ---- LEAVE-FREE, ROUND-T2 R2: the room-exit calls' answers, through the
        // production stepper (RoomExitLeaveRule.RoomExitAttempts) with a stub
        // transport: each entry is one attempt's answer (200 a 2xx, 0 no answer,
        // -1 an attempt refused in this process); the stub has no more answers
        // than it is given.

        private static RoomExitLeaveRule.RoomExitAttempts Send(string tag, params long[] answers)
        {
            var run = new RoomExitLeaveRule.RoomExitAttempts(tag);
            for (int i = 0; i < answers.Length; i++)
            {
                long s = answers[i];
                if (!run.Answered(s >= 200 && s < 300, s < 0 ? 0 : s, s < 0)) break;
            }
            return run;
        }

        private static void AnswerCases(SelfTestResult r)
        {
            var team = Send("2v2-EXIT", 404, 200, 200);
            var ranked = Send("1v1-EXIT", 404, 200, 200);
            Check(r, "room-exit answer: an old server's 404 is logged, not sent again and shows nothing (2v2 and ranked)",
                  team.Sent == 1 && ranked.Sent == 1 && !team.Ok && !team.Warn && !ranked.Warn
                  && team.Notice == null && ranked.Notice == null
                  && team.Line.StartsWith("[2v2-EXIT] ", StringComparison.Ordinal) && team.Line.Contains("404") && team.Line.Contains("nothing shown")
                  && ranked.Line.StartsWith("[1v1-EXIT] ", StringComparison.Ordinal) && ranked.Line.Contains("404") && ranked.Line.Contains("nothing shown")
                  && team.Line.IndexOf("minute", StringComparison.OrdinalIgnoreCase) < 0,
                  "sends=" + team.Sent + "/" + ranked.Sent + " notice=" + (team.Notice ?? "none") + " / " + team.Line + " / " + ranked.Line);

            var net = Send("2v2-EXIT", 0, 0, 0, 0, 0);
            var five = Send("1v1-EXIT", 503, 502, 500, 503);
            Check(r, "room-exit retry: one send and at most two retries on a network error or a 5xx",
                  RoomExitLeaveRule.RoomExitMaxAttempts == 3 && net.Sent == 3 && five.Sent == 3 && net.Warn && five.Warn
                  && net.Notice == null && five.Notice == null,
                  "bound=" + RoomExitLeaveRule.RoomExitMaxAttempts + " network=" + net.Sent + " 5xx=" + five.Sent);

            var four = new StringBuilder();
            bool allOnce = true;
            foreach (long s in new long[] { 400, 401, 403, 404, 409, 422 })
            {
                var run = Send("2v2-EXIT", s, s, s);
                if (run.Sent != 1 || run.Notice != null) allOnce = false;
                four.Append(s).Append('=').Append(run.Sent).Append(' ');
            }
            Check(r, "room-exit retry: a 4xx is never sent again", allOnce, four.ToString().Trim());

            var late = Send("2v2-EXIT", 0, 200, 200);
            var once = Send("2v2-EXIT", 200, 200);
            Check(r, "room-exit retry: a 2xx ends the sends, and its line names no id",
                  late.Sent == 2 && late.Ok && once.Sent == 1 && once.Ok && !once.Warn && once.Notice == null
                  && once.Line.StartsWith("[2v2-EXIT] ", StringComparison.Ordinal) && once.Line.IndexOf(Fence, StringComparison.Ordinal) < 0,
                  "after a network error=" + late.Sent + " first=" + once.Sent + " / " + once.Line);

            var here = Send("2v2-EXIT", -1, 200);
            Check(r, "room-exit send: an attempt refused in this process ends the send, with no notice",
                  here.Sent == 1 && !here.Ok && here.Done && here.Notice == null, "sends=" + here.Sent + " / " + here.Line);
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
