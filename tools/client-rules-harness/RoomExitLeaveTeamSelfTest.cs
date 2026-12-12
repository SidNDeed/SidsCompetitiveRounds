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
            new object[] { true,  false, true,  true,  false, RoomExitLeaveRule.RoomExitRoute, "confirmed" },
            new object[] { true,  false, true,  true,  true,  RoomExitLeaveRule.RoomExitRoute, "confirmed" },
        };

        internal static SelfTestResult SelfTest()
        {
            var r = new SelfTestResult();
            // the static marks read a record of their own, empty, for this run
            RoomExitMarks.AttachRecord(RoomLandingRecord.InMemory(() => DateTime.UtcNow));
            TableCases(r);
            MarkCases(r);
            EveryModeCases(r);
            FlowCases(r);
            FenceCases(r);
            ShapeCases(r);
            ReturnCases(r);
            HeldCases(r);
            FfaExitCases(r);
            RecordCases(r);
            // the static marks are left as a fresh seat holds them
            RoomExitMarks.EveryRoomJoined(null, false);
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
            bool kept = m.BattleStartedIn(Room);
            m.NoteRoomJoined(Room); m.NoteConfirmedLeave(Room);
            var d = ExitOf(m, Room, team, false);
            Check(r, "every mode: 2v2, a battle, a lost connection's exit (the battle fact still stands after it), the same room joined again, a confirmed leave -> the room-exit route",
                  Is(lost, null, "transport") && kept && Is(d, RoomExitLeaveRule.RoomExitRoute, "confirmed") && d.Phase == RoomExitLeaveRule.PhaseBattle,
                  "after the exit battle=" + YN(kept) + " " + Got(d));

            m = new RoomExitMarks("ovt_");
            m.NoteRoomAssembled(OvtRoom); m.NoteRoomJoined(OvtRoom); m.NoteBattleStarted(OvtRoom);
            lost = ExitOf(m, OvtRoom, ovt, true);
            kept = m.BattleStartedIn(OvtRoom);
            m.NoteRoomJoined(OvtRoom); m.NoteConfirmedLeave(OvtRoom);
            d = ExitOf(m, OvtRoom, ovt, false);
            Check(r, "every mode: 1v2, a battle, a lost connection's exit (the battle fact still stands after it), the same room joined again, a confirmed leave -> the in-room tag",
                  Is(lost, null, "transport") && kept && Is(d, tag, "confirmed"),
                  "after the exit battle=" + YN(kept) + " " + Got(d));

            // fresh marks (a relaunch), the hold return's join, a confirmed leave
            m = new RoomExitMarks("team_");
            m.NoteRoomJoined(Room); m.NoteConfirmedLeave(Room);
            d = ExitOf(m, Room, team, false);
            Check(r, "every mode: 2v2, fresh marks (a relaunch), the hold return's join, a confirmed leave -> the room-exit route (an unknown history counts as a battle)",
                  Is(d, RoomExitLeaveRule.RoomExitRoute, "confirmed") && d.Phase == RoomExitLeaveRule.PhaseBattle, Got(d));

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
            Check(r, "every mode: 2v2, the assembled room's second landing in this process, a confirmed leave -> the room-exit route",
                  Is(d, RoomExitLeaveRule.RoomExitRoute, "confirmed"), Got(d));

            // an assembly of one room makes no other room's join fresh
            m = new RoomExitMarks("team_");
            m.NoteRoomAssembled(OtherRoom); m.NoteRoomJoined(Room); m.NoteConfirmedLeave(Room);
            d = ExitOf(m, Room, team, false);
            Check(r, "every mode: 2v2, one room assembled and another joined, a confirmed leave -> the room-exit route",
                  Is(d, RoomExitLeaveRule.RoomExitRoute, "confirmed"), Got(d));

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
            bool keptAtExit = m.BattleStartedIn(Room);
            m.NoteRoomAssembled(OtherRoom); m.NoteRoomJoined(OtherRoom);
            bool b, c;
            m.TakeAtExit(Room, out b, out c);
            m.NoteConfirmedLeave(OtherRoom);
            d = ExitOf(m, OtherRoom, team, false);
            Check(r, "every mode: 2v2, another room joined from a fresh assembly drops the first room's battle fact",
                  keptAtExit && !b && Is(d, "", "confirmed"),
                  "after the exit battle=" + YN(keptAtExit) + " after the other landing=" + YN(b) + " next room " + Got(d));

            // precedence (1): a standing battle fact of the room outlasts a would-be fresh landing
            m = new RoomExitMarks("team_");
            m.NoteBattleStarted(Room); m.NoteRoomAssembled(Room); m.NoteRoomJoined(Room); m.NoteConfirmedLeave(Room);
            d = ExitOf(m, Room, team, false);
            Check(r, "every mode: 2v2, a standing battle fact of the room outlasts the assembly and the first landing of the same room",
                  Is(d, RoomExitLeaveRule.RoomExitRoute, "confirmed"), Got(d));

            // the price of the default: a second landing with no battle seen reads after a battle
            m = new RoomExitMarks("team_");
            m.NoteRoomAssembled(Room); m.NoteRoomJoined(Room);
            ExitOf(m, Room, team, false);
            m.NoteRoomJoined(Room); m.NoteConfirmedLeave(Room);
            d = ExitOf(m, Room, team, false);
            Check(r, "every mode: 2v2, a second landing of the same room with no battle seen, a confirmed leave -> the room-exit route (after a battle)",
                  Is(d, RoomExitLeaveRule.RoomExitRoute, "confirmed") && d.Phase == RoomExitLeaveRule.PhaseBattle, Got(d));

            // the life of the fresh case: another room assembled ends it before any landing
            m = new RoomExitMarks("team_");
            m.NoteRoomAssembled(Room); m.NoteRoomAssembled(OtherRoom); m.NoteRoomJoined(Room); m.NoteConfirmedLeave(Room);
            d = ExitOf(m, Room, team, false);
            Check(r, "every mode: 2v2, a room assembled, then another assembled, then the first joined -> the room-exit route (the fresh case ended)",
                  Is(d, RoomExitLeaveRule.RoomExitRoute, "confirmed"), Got(d));

            // the life of the fresh case: any landing ends it, another room's included
            m = new RoomExitMarks("team_");
            m.NoteRoomAssembled(Room); m.NoteRoomJoined(OtherRoom); m.NoteRoomJoined(Room); m.NoteConfirmedLeave(Room);
            d = ExitOf(m, Room, team, false);
            Check(r, "every mode: 2v2, a room assembled, another room landed first, then the assembled room -> the room-exit route (any landing ends the fresh case)",
                  Is(d, RoomExitLeaveRule.RoomExitRoute, "confirmed"), Got(d));

            // the static helper reaches both modes' assembly
            RoomExitMarks.EveryRoomAssembled("team_room-every-asm");
            RoomExitMarks.EveryRoomAssembled("ovt_room-every-asm");
            bool ta = RoomExitMarks.Team2v2.IsFirstAssembledLanding("team_room-every-asm");
            bool oa = RoomExitMarks.Ovt1v2.IsFirstAssembledLanding("ovt_room-every-asm");
            RoomExitMarks.EveryRoomJoined(null, false);
            Check(r, "every mode: the assembly helper reaches the team marks and the 1v2 marks",
                  ta && oa, "team=" + YN(ta) + " 1v2=" + YN(oa));
        }

        // ---- fix 2, G1: the record of landings kept outside the process --------------------

        /// <summary>A store the harness can rebuild: what the file on disk holds
        /// between two processes.</summary>
        private sealed class Store
        {
            internal string Text;
            internal int Writes;
            internal bool FailRead, FailWrite;
            internal readonly System.Collections.Generic.List<string> Logs = new System.Collections.Generic.List<string>();
            internal DateTime Now = new DateTime(2026, 11, 27, 12, 0, 0, DateTimeKind.Utc);
        }

        /// <summary>A record over the store, as one process builds it.</summary>
        private static RoomLandingRecord Over(Store s)
        {
            return new RoomLandingRecord(
                () => { if (s.FailRead) throw new System.IO.IOException("read refused"); return s.Text; },
                t => { if (s.FailWrite) throw new System.IO.IOException("write refused"); s.Text = t; s.Writes++; },
                () => s.Now,
                l => s.Logs.Add(l));
        }

        /// <summary>Process 1 assembles and lands in `room` (a battle there or
        /// not) and ends with no exit; process 2 builds new marks over the same
        /// store, the assembly feed names the same room, the landing, a
        /// confirmed leave.</summary>
        private static RoomExitLeaveRule.Decision AfterRestart(string prefix, string room, RoomExitLeaveRule.LeaveTable t, bool battle, Store s)
        {
            var p1 = new RoomExitMarks(prefix, Over(s));
            p1.NoteRoomAssembled(room); p1.NoteRoomJoined(room);
            if (battle) p1.NoteBattleStarted(room);
            var p2 = new RoomExitMarks(prefix, Over(s));
            p2.NoteRoomAssembled(room); p2.NoteRoomJoined(room); p2.NoteConfirmedLeave(room);
            return ExitOf(p2, room, t, false);
        }

        private static void RecordCases(SelfTestResult r)
        {
            var team = RoomExitLeaveRule.LeaveTable.Team2v2;
            var ovt = RoomExitLeaveRule.LeaveTable.Ovt1v2;
            string tag = TransportExit.InRoomExitTag;

            var dt = AfterRestart("team_", Room, team, true, new Store());
            var dov = AfterRestart("ovt_", OvtRoom, ovt, true, new Store());
            Check(r, "record: a battle, the game started again, the same room assembled and landed in, a confirmed leave -> the after-battle cell in both modes",
                  Is(dt, RoomExitLeaveRule.RoomExitRoute, "confirmed") && dt.Phase == RoomExitLeaveRule.PhaseBattle && Is(dov, tag, "confirmed"),
                  Got(dt) + " / " + Got(dov));

            dt = AfterRestart("team_", Room, team, false, new Store());
            dov = AfterRestart("ovt_", OvtRoom, ovt, false, new Store());
            Check(r, "record: no battle seen, the game started again, the same room assembled and landed in, a confirmed leave -> the after-battle cell in both modes (the unknown history)",
                  Is(dt, RoomExitLeaveRule.RoomExitRoute, "confirmed") && dt.Phase == RoomExitLeaveRule.PhaseBattle && Is(dov, tag, "confirmed"),
                  Got(dt) + " / " + Got(dov));

            // control: a room not on the record (the record holds another room) reads fresh
            var s = new Store();
            var p0 = new RoomExitMarks("team_", Over(s));
            p0.NoteRoomJoined(OtherRoom);
            var pt = new RoomExitMarks("team_", Over(s));
            pt.NoteRoomAssembled(Room); pt.NoteRoomJoined(Room); pt.NoteConfirmedLeave(Room);
            dt = ExitOf(pt, Room, team, false);
            var po = new RoomExitMarks("ovt_", Over(s));
            po.NoteRoomAssembled(OvtRoom); po.NoteRoomJoined(OvtRoom); po.NoteConfirmedLeave(OvtRoom);
            dov = ExitOf(po, OvtRoom, ovt, false);
            Check(r, "record: control, a room not on the record, assembled and landed in, a confirmed leave before any battle -> the untagged leave in both modes",
                  s.Text != null && s.Text.Contains(OtherRoom) && Is(dt, "", "confirmed") && Is(dov, "", "confirmed"),
                  "on record=" + YN(s.Text != null && s.Text.Contains(OtherRoom)) + " " + Got(dt) + " / " + Got(dov));

            // the landing is written before the rule returns, with no exit after it
            s = new Store();
            var pw = new RoomExitMarks("team_", Over(s));
            pw.NoteRoomAssembled(Room); pw.NoteRoomJoined(Room);
            bool written = s.Writes == 1 && s.Text != null && s.Text.Contains(Room);
            Check(r, "record: the landing is on the store when the landing's rule returns",
                  written, "writes=" + s.Writes);

            // the cap: 65 rooms landed, the oldest goes; both counts are written out,
            // independent of MaxRooms, so a changed cap reds the case (ROUND-T2 R3)
            s = new Store();
            var cap = Over(s);
            for (int i = 0; i < 65; i++) { cap.Note("team_cap-" + i); s.Now = s.Now.AddSeconds(1); }
            var capRead = Over(s);
            Check(r, "record: at most 64 rooms, the oldest pruned at the write",
                  capRead.Count == 64 && !capRead.Holds("team_cap-0") && capRead.Holds("team_cap-64"),
                  "count=" + capRead.Count + " oldest=" + YN(capRead.Holds("team_cap-0")));

            // P2-N2 (client fold 7 fix 1): 64 rooms stamped an hour ahead of the clock (a clock set
            // back), then a landing: the room just noted is kept, the oldest of the others goes
            s = new Store();
            var ahead = Over(s);
            DateTime clockNow = s.Now;
            s.Now = clockNow.AddHours(1);
            for (int i = 0; i < 64; i++) { ahead.Note("team_ahead-" + i); s.Now = s.Now.AddSeconds(1); }
            s.Now = clockNow;
            ahead.Note("team_ahead-new");
            var aheadRead = Over(s);
            Check(r, "record: with 64 rooms stamped ahead of the clock, the room a landing notes is kept and the oldest other goes",
                  aheadRead.Count == 64 && aheadRead.Holds("team_ahead-new") && !aheadRead.Holds("team_ahead-0") && aheadRead.Holds("team_ahead-63"),
                  "count=" + aheadRead.Count + " new=" + YN(aheadRead.Holds("team_ahead-new")) + " oldest=" + YN(aheadRead.Holds("team_ahead-0")));

            // the age: 23 hours old still holds, 25 hours old neither holds nor survives a write
            s = new Store();
            var age = Over(s);
            age.Note(Room);
            s.Now = s.Now.AddHours(23);
            bool young = Over(s).Holds(Room);
            s.Now = s.Now.AddHours(2);
            var old = Over(s);
            bool oldHolds = old.Holds(Room);
            old.Note(OtherRoom);
            Check(r, "record: nothing older than 24 hours, pruned at each write",
                  young && !oldHolds && !s.Text.Contains(Room + "\t") && s.Text.Contains(OtherRoom),
                  "23h=" + YN(young) + " 25h=" + YN(oldHolds) + " kept after the write=" + YN(s.Text.Contains(Room + "\t")));

            // a file that cannot be parsed counts as empty, logged once; the next write is whole
            s = new Store { Text = "not a record\n" + Room + "\t1" };
            var bad = Over(s);
            bool badHolds = bad.Holds(Room) || bad.Holds(Room);
            int badLogs = s.Logs.Count;
            bad.Note(OtherRoom);
            System.Collections.Generic.Dictionary<string, DateTime> parsed;
            bool whole = RoomLandingRecord.TryParse(s.Text, out parsed) && parsed.Count == 1;
            Check(r, "record: a file that cannot be parsed counts as empty, is logged once, and the next write is a whole record",
                  !badHolds && badLogs == 1 && whole, "held=" + YN(badHolds) + " logs=" + badLogs + " whole=" + YN(whole));

            s = new Store { Text = RoomLandingRecord.Header + "\n" + Room + "\tnot-seconds\n" };
            Check(r, "record: a line that is not a name, a TAB and whole seconds makes the file unparseable",
                  !Over(s).Holds(Room) && s.Logs.Count == 1, "logs=" + s.Logs.Count);

            // a read or a write that fails: logged once, this process goes on
            s = new Store { FailRead = true };
            var fr = Over(s);
            bool frHolds = fr.Holds(Room) || fr.Holds(Room);
            Check(r, "record: a record that cannot be read counts as empty and is logged once",
                  !frHolds && s.Logs.Count == 1, "held=" + YN(frHolds) + " logs=" + s.Logs.Count);

            s = new Store { FailWrite = true };
            var fm = new RoomExitMarks("team_", Over(s));
            fm.NoteRoomAssembled(Room); fm.NoteRoomJoined(Room);
            fm.NoteRoomAssembled(OtherRoom); fm.NoteRoomJoined(OtherRoom);
            fm.NoteRoomAssembled(Room); fm.NoteRoomJoined(Room); fm.NoteConfirmedLeave(Room);
            var dfw = ExitOf(fm, Room, team, false);
            Check(r, "record: a write that fails is logged once and this process still knows the room",
                  s.Logs.Count == 1 && s.Text == null && Is(dfw, RoomExitLeaveRule.RoomExitRoute, "confirmed"), "logs=" + s.Logs.Count + " " + Got(dfw));

            // a spectator's landing: no mark changes and nothing is recorded
            s = new Store();
            RoomExitMarks.AttachRecord(Over(s));
            RoomExitMarks.EveryRoomAssembled("team_room-spectated-seat");
            RoomExitMarks.EveryRoomJoined("team_room-spectated", true);
            RoomExitMarks.EveryRoomJoined("ovt_room-spectated", true);
            bool stillFresh = RoomExitMarks.Team2v2.IsFirstAssembledLanding("team_room-spectated-seat");
            int specWrites = s.Writes;
            RoomExitMarks.EveryRoomJoined("team_room-spectated-seat", false);
            RoomExitMarks.EveryBattleStarted("team_room-spectated-seat");
            RoomExitMarks.EveryRoomJoined("team_room-spectated", true);
            bool battleKept = RoomExitMarks.Team2v2.BattleStartedIn("team_room-spectated-seat");
            bool spectatedOnRecord = s.Text != null && s.Text.Contains("room-spectated\t");
            RoomExitMarks.AttachRecord(RoomLandingRecord.InMemory(() => DateTime.UtcNow));
            RoomExitMarks.EveryRoomJoined(null, false);
            Check(r, "record: a spectator's landing changes no mark (the fresh case and the seat room's battle fact stand) and is never recorded",
                  stillFresh && specWrites == 0 && battleKept && !spectatedOnRecord && s.Writes == 1,
                  "fresh=" + YN(stillFresh) + " writes before the seat=" + specWrites + " battle kept=" + YN(battleKept) + " spectated recorded=" + YN(spectatedOnRecord));

            // ADD 1, A1: seconds beyond a DateTime's range: the parse refuses them (no exception),
            // the record counts as empty, logged once, and the next write is a whole record
            s = new Store { Text = RoomLandingRecord.Header + "\n" + Room + "\t999999999999\n" };
            bool refused, emptyAndLogged = false, wholeAfter = false;
            try
            {
                System.Collections.Generic.Dictionary<string, DateTime> ignored;
                refused = !RoomLandingRecord.TryParse(s.Text, out ignored);
            }
            catch (Exception) { refused = false; }
            try
            {
                var big = Over(s);
                emptyAndLogged = !big.Holds(Room) && big.Count == 0 && s.Logs.Count == 1;
                big.Note(OtherRoom);
                wholeAfter = Over(s).Holds(OtherRoom) && !s.Text.Contains("999999999999");
            }
            catch (Exception) { }
            Check(r, "record: seconds beyond a DateTime's range are refused by the parse, the record counts as empty and is logged once, and the next write is a whole record that reads back",
                  refused && emptyAndLogged && wholeAfter,
                  "refused=" + YN(refused) + " empty and logged once=" + YN(emptyAndLogged) + " whole after=" + YN(wholeAfter));

            // ADD 1, A1: the same file through AttachRecord: the attached record is the one over the
            // store, and a landing after it writes the store
            s = new Store { Text = RoomLandingRecord.Header + "\n" + Room + "\t999999999999\n" };
            bool attachedWrites = false;
            try
            {
                RoomExitMarks.AttachRecord(Over(s));
                RoomExitMarks.EveryRoomAssembled("team_room-after-attach");
                RoomExitMarks.EveryRoomJoined("team_room-after-attach", false);
                attachedWrites = s.Writes == 1 && Over(s).Holds("team_room-after-attach");
            }
            catch (Exception) { }
            RoomExitMarks.AttachRecord(RoomLandingRecord.InMemory(() => DateTime.UtcNow));
            RoomExitMarks.EveryRoomJoined(null, false);
            Check(r, "record: a record that cannot be parsed, attached to the static marks, is the record over the store and the next landing writes it",
                  attachedWrites, "writes=" + s.Writes);

            // ADD 1, A2: the writer writes only what the parser reads back
            s = new Store();
            var tm = new RoomExitMarks("team_", Over(s));
            string tabbed = "team_room\tunder-test";
            tm.NoteRoomAssembled(tabbed); tm.NoteRoomJoined(tabbed);
            tm.NoteRoomAssembled(tabbed); tm.NoteRoomJoined(tabbed); tm.NoteConfirmedLeave(tabbed);
            var dtab = ExitOf(tm, tabbed, team, false);
            Check(r, "record: a name holding a TAB, CR or LF is left out of the file and logged once, and this process still knows the room",
                  s.Text == null && s.Writes == 0 && s.Logs.Count == 1 && Is(dtab, RoomExitLeaveRule.RoomExitRoute, "confirmed"),
                  "writes=" + s.Writes + " logs=" + s.Logs.Count + " " + Got(dtab));

            // the file's own form: written, then read back the same
            var rooms = new System.Collections.Generic.Dictionary<string, DateTime>(StringComparer.Ordinal);
            rooms["team_a"] = new DateTime(2026, 11, 27, 1, 0, 0, DateTimeKind.Utc);
            rooms["ovt_b"] = new DateTime(2026, 11, 27, 2, 0, 0, DateTimeKind.Utc);
            System.Collections.Generic.Dictionary<string, DateTime> back;
            bool rt = RoomLandingRecord.TryParse(RoomLandingRecord.Format(rooms), out back)
                      && back.Count == 2 && back["team_a"] == rooms["team_a"] && back["ovt_b"] == rooms["ovt_b"];
            Check(r, "record: the file's form reads back what it wrote",
                  rt, RoomLandingRecord.Format(rooms).Replace("\n", " | "));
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
            Check(r, "2v2 held: with LEAVE-FREE-1's table every confirmed cell sends, so no cell reaches the seat-held notice",
                  tells == 0, "telling combinations=" + tells + " at " + where.ToString().Trim());

            // the notice's own rule, on turn 2's table written out by hand (nothing sent after a battle)
            var turn2 = new RoomExitLeaveRule.LeaveTable(null, "", null, null);
            int tells2 = 0;
            bool only2 = true;
            var where2 = new StringBuilder();
            for (int i = 0; i < 32; i++)
            {
                bool fence = (i & 16) != 0, flight = (i & 8) != 0, battle = (i & 4) != 0, confirmed = (i & 2) != 0, transport = (i & 1) != 0;
                var d = RoomExitLeaveRule.Decide(turn2, fence ? Fence : null, flight, battle, confirmed, transport);
                if (!RoomExitLeaveRule.TellsSeatHeld(d)) continue;
                tells2++;
                where2.Append(i).Append(' ');
                if (!(fence && !flight && battle && confirmed)) only2 = false;
            }
            Check(r, "2v2 held: on a table that sends nothing after a battle, the notice shows in the two confirmed cells after a battle and in no other cell",
                  tells2 == 2 && only2, "telling combinations=" + tells2 + " at " + where2.ToString().Trim());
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

            // only the confirmed leave sends (a set fence, nothing in flight, with or without a
            // transport cause beside it): the untagged leave before any battle, the room-exit
            // route after one (LEAVE-FREE-1's table over turn 2's cells)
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
                if (!(fence && !flight && confirmed) || d.Cause != (battle ? RoomExitLeaveRule.RoomExitRoute : "")) onlyThatCell = false;
            }
            Check(r, "2v2 table: only the confirmed leave sends: the untagged leave before any battle, the room-exit route after one",
                  sent == 4 && onlyThatCell, "sending combinations=" + sent + " " + sends.ToString().Trim());

            // U7: after a battle started, never the untagged queue leave (it can cancel a played
            // series), whatever the other inputs; only the confirmed leave sends, the room-exit route
            int untagged = 0, routeSent = 0;
            for (int i = 0; i < 32; i++)
            {
                // the battle bit (4) is held true below: each of the 16 combinations is read once
                if ((i & 4) != 0) continue;
                bool fence = (i & 16) != 0, flight = (i & 8) != 0, confirmed = (i & 2) != 0, transport = (i & 1) != 0;
                var d = Decide(fence, flight, true, confirmed, transport);
                if (!d.Send) continue;
                if (d.Cause == RoomExitLeaveRule.RoomExitRoute && fence && !flight && confirmed) routeSent++;
                else untagged++;
            }
            Check(r, "2v2 integrity: with a battle started no combination sends the untagged leave, and only the confirmed leave sends the room-exit route",
                  untagged == 0 && routeSent == 2, "other sends after a battle=" + untagged + " room-exit sends=" + routeSent + " of 16");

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

            RoomExitMarks.EveryRoomJoined(Room, false);
            RoomExitMarks.EveryConfirmedLeave(Room);
            RoomExitMarks.Team2v2.TakeAtExit(Room, out tb, out tc);
            RoomExitMarks.EveryRoomJoined(OvtRoom, false);
            RoomExitMarks.EveryConfirmedLeave(OvtRoom);
            RoomExitMarks.Ovt1v2.TakeAtExit(OvtRoom, out ob, out oc);
            Check(r, "every mode: the confirmed-leave helper reaches the team marks and the 1v2 marks",
                  tc && oc, "team=" + YN(tc) + " 1v2=" + YN(oc));

            // fresh assemblies (rooms this process never joined), so the battle
            // fact can come from the battle-start helper alone
            bool tb0, ob0;
            RoomExitMarks.EveryRoomAssembled("team_room-every-battle");
            RoomExitMarks.EveryRoomJoined("team_room-every-battle", false);
            RoomExitMarks.Team2v2.TakeAtExit("team_room-every-battle", out tb0, out tc);
            RoomExitMarks.EveryBattleStarted("team_room-every-battle");
            RoomExitMarks.Team2v2.TakeAtExit("team_room-every-battle", out tb, out tc);
            RoomExitMarks.EveryRoomAssembled("ovt_room-every-battle");
            RoomExitMarks.EveryRoomJoined("ovt_room-every-battle", false);
            RoomExitMarks.Ovt1v2.TakeAtExit("ovt_room-every-battle", out ob0, out oc);
            RoomExitMarks.EveryBattleStarted("ovt_room-every-battle");
            RoomExitMarks.Ovt1v2.TakeAtExit("ovt_room-every-battle", out ob, out oc);
            Check(r, "every mode: the battle-start helper reaches the team marks and the 1v2 marks",
                  !tb0 && tb && !ob0 && ob, "team before=" + YN(tb0) + " after=" + YN(tb) + " 1v2 before=" + YN(ob0) + " after=" + YN(ob));

            // ROUND-T2 R1: a landing elsewhere clears a room's battle mark only when no
            // departure from that room is confirmed; a confirmed departure not yet
            // planned keeps both marks to its own exit. Both halves, in both modes.
            RoomExitMarks.EveryRoomJoined("team_room-every-clear", false);
            RoomExitMarks.EveryBattleStarted("team_room-every-clear");
            RoomExitMarks.EveryRoomJoined(OtherRoom, false);
            RoomExitMarks.Team2v2.TakeAtExit("team_room-every-clear", out tb, out tc);
            RoomExitMarks.EveryRoomJoined("ovt_room-every-clear", false);
            RoomExitMarks.EveryBattleStarted("ovt_room-every-clear");
            RoomExitMarks.EveryRoomJoined("ovt_another-room", false);
            RoomExitMarks.Ovt1v2.TakeAtExit("ovt_room-every-clear", out ob, out oc);
            Check(r, "every mode: the room-join helper clears the team marks and the 1v2 marks of a room with no confirmed departure",
                  !tb && !tc && !ob && !oc, "team battle=" + YN(tb) + " confirmed=" + YN(tc) + " 1v2 battle=" + YN(ob) + " confirmed=" + YN(oc));

            bool tbKept, tcKept, obKept, ocKept;
            RoomExitMarks.EveryRoomJoined(Room, false);
            RoomExitMarks.EveryConfirmedLeave(Room);
            RoomExitMarks.EveryBattleStarted(Room);
            RoomExitMarks.EveryRoomJoined(OtherRoom, false);
            RoomExitMarks.Team2v2.TakeAtExit(Room, out tbKept, out tcKept);
            RoomExitMarks.EveryRoomJoined(OvtRoom, false);
            RoomExitMarks.EveryConfirmedLeave(OvtRoom);
            RoomExitMarks.EveryBattleStarted(OvtRoom);
            RoomExitMarks.EveryRoomJoined("ovt_another-room", false);
            RoomExitMarks.Ovt1v2.TakeAtExit(OvtRoom, out obKept, out ocKept);
            Check(r, "every mode: a confirmed departure not yet planned keeps its team marks and its 1v2 marks through a landing elsewhere, to its own exit",
                  tbKept && tcKept && obKept && ocKept,
                  "team battle=" + YN(tbKept) + " confirmed=" + YN(tcKept) + " 1v2 battle=" + YN(obKept) + " confirmed=" + YN(ocKept));

            // a team room's facts never reach the 1v2 marks, and the other way round
            RoomExitMarks.EveryRoomJoined(Room, false);
            RoomExitMarks.EveryConfirmedLeave(Room);
            RoomExitMarks.EveryBattleStarted(Room);
            RoomExitMarks.Ovt1v2.TakeAtExit(Room, out ob, out oc);
            RoomExitMarks.EveryRoomJoined(null, false);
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
            m.NoteRoomAssembled(Room);
            m.NoteRoomJoined(Room);
            m.NoteBattleStarted(Room);
            m.NoteConfirmedLeave(Room);
            d = Exit(m, Fence, false, false);
            Check(r, "2v2 flow: game 1 over, the picks of game 2, the player's own exit -> the room-exit route (the queue leave reads every leave alike, the room-exit route moves no series)",
                  Is(d, RoomExitLeaveRule.RoomExitRoute, "confirmed"), Got(d));

            m = new RoomExitMarks("team_");
            m.NoteRoomAssembled(Room);
            m.NoteRoomJoined(Room);
            m.NoteBattleStarted(Room);
            m.NoteConfirmedLeave(Room);
            d = Exit(m, Fence, false, true);
            Check(r, "2v2 flow: a confirmed leave after a battle with a transport cause also recorded -> the room-exit route",
                  Is(d, RoomExitLeaveRule.RoomExitRoute, "confirmed"), Got(d));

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
            m.NoteRoomAssembled(Room);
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
            m.NoteRoomAssembled(Room);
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
            Check(r, "2v2 shape: the team table sends the untagged leave before a battle, the room-exit route after one, and nothing for transport",
                  t.ConfirmedNoBattle == "" && t.ConfirmedBattle == RoomExitLeaveRule.RoomExitRoute && t.TransportBattle == null && t.TransportNoBattle == null,
                  "confirmed battle=" + Shown(t.ConfirmedBattle) + " confirmed no battle=" + Shown(t.ConfirmedNoBattle)
                  + " transport=" + Shown(t.TransportBattle) + "/" + Shown(t.TransportNoBattle));

            var sent = RoomExitLeaveRule.Decide(t, Fence, false, false, true, false);
            var after = RoomExitLeaveRule.Decide(t, Fence, false, true, true, false);
            string l1 = RoomExitLeaveRule.LogLine("2v2-EXIT", sent);
            string l2 = RoomExitLeaveRule.LogLine("2v2-EXIT", after);
            Check(r, "2v2 log: the line names the cause sent or none, the phase and why, and no id",
                  l1 == "[2v2-EXIT] leave cause=\"\" phase=no battle yet why=confirmed"
                  && l2 == "[2v2-EXIT] leave cause=room-exit phase=battle started why=confirmed"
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
