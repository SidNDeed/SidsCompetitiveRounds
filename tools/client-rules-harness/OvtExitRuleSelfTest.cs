using System.Text;

namespace CompetitiveRounds
{
    /// <summary>Suite "ovtexit": which exit from a 1v2 room is told to the
    /// server.</summary>
    internal static class OvtExitRuleCases
    {
        internal sealed class SelfTestResult
        {
            internal int Passed;
            internal int Failed;
            internal readonly StringBuilder Report = new StringBuilder();
        }

        private const string Room = "ovt_5c1e", Other = "ovt_77aa", Series = "7d1f0c52-0000-4000-8000-000000000002";

        internal static SelfTestResult SelfTest()
        {
            var r = new SelfTestResult();
            Exit(r, "a confirmed leave frees the own seat and keeps the series", Room, Room, Series, "in_room_exit");
            Exit(r, "no confirmed leave (a dropped connection, a throw to the menu)", null, Room, Series, null);
            Exit(r, "a leave confirmed in another room", Other, Room, Series, null);
            Exit(r, "a confirmed leave without a series held", Room, Room, null, null);
            Exit(r, "a confirmed leave with an empty series", Room, Room, "", null);
            Exit(r, "a 2v2 room", "team_1", "team_1", Series, null);
            Exit(r, "an FFA room", "ffa_1", "ffa_1", Series, null);
            Exit(r, "a ranked room", "ranked_1", "ranked_1", Series, null);
            Exit(r, "an unknown room", "", "", Series, null);
            Exit(r, "no room name", null, null, Series, null);

            // A confirmed leave is used up by the exit that reads it: the same room
            // joined again and then lost is a lost connection.
            OvtExitRule.NoteConfirmedLeave(Room);
            OvtExitRule.CauseAtExit(Room, Series);
            Same(r, "the next exit from the same room", null, OvtExitRule.CauseAtExit(Room, Series));
            // Also by an exit that sends nothing.
            OvtExitRule.NoteConfirmedLeave(Room);
            OvtExitRule.CauseAtExit(Room, null);
            Same(r, "after an exit without a series", null, OvtExitRule.CauseAtExit(Room, Series));
            // The word the server knows as "from inside the room".
            Same(r, "the cause is an in-room one", "True", TransportExit.IsInRoomTag("in_room_exit").ToString());
            return r;
        }

        private static void Exit(SelfTestResult r, string what, string confirmed, string room, string series, string want)
        {
            OvtExitRule.NoteConfirmedLeave(confirmed);
            Same(r, what, want, OvtExitRule.CauseAtExit(room, series));
        }

        private static void Same(SelfTestResult r, string what, string want, string got)
        {
            bool ok = want == got;
            if (ok) r.Passed++; else r.Failed++;
            r.Report.Append(ok ? "PASS | " : "FAIL | ").Append(what).Append(": want ").Append(want ?? "nothing")
             .Append(", got ").Append(got ?? "nothing").Append('\n');
        }
    }
}
