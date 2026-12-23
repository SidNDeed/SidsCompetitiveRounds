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
            At(Room, Series);
            Same(r, "the next exit from the same room", null, At(Room, Series));
            // Also by an exit that sends nothing.
            OvtExitRule.NoteConfirmedLeave(Room);
            At(Room, null);
            Same(r, "after an exit without a series", null, At(Room, Series));
            // The word the server knows as "from inside the room".
            Same(r, "the cause is an in-room one", "True", TransportExit.IsInRoomTag("in_room_exit").ToString());

            // The two who stay when the third one leaves a running game.
            Stay(r, "another fighter left the running game: the own seat, no leave record", Room, Series, "in_room_timeout");
            Stay(r, "another fighter left another room", Other, Series, null);
            Stay(r, "another series is held since", Room, "7d1f0c52-0000-4000-8000-000000000003", null);
            Stay(r, "no series was held when they left", Room, null, null);
            Stay(r, "no game runs: before the first battle, or the game has ended", Room, Series, null, runs: false);
            Stay(r, "the own connection was lost", Room, Series, null, lost: true);
            Stay(r, "a server that does not know the cause", Room, Series, null, knows: false);
            OvtExitRule.NoteConfirmedLeave(Room);
            Stay(r, "a confirmed leave comes first", Room, Series, "in_room_exit");
            OvtExitRule.NoteConfirmedLeave(Room);
            Stay(r, "and does not ask for the game or the server", Room, Series, "in_room_exit", runs: false, knows: false);
            OvtExitRule.NoteOtherLeft("team_1", Series);
            Same(r, "a 2v2 room where another fighter left", null, At("team_1", Series));
            OvtExitRule.NoteOtherLeft(Room, Series);
            At(Room, Series);
            Same(r, "the note is used up by the exit", null, At(Room, Series));
            OvtExitRule.NoteOtherLeft(Room, Series);
            OvtExitRule.NoteJoined();
            Same(r, "a return into the same room ends the note", null, At(Room, Series));
            OvtExitRule.NoteConfirmedLeave(Room);
            OvtExitRule.NoteJoined();
            Same(r, "and leaves a confirmed leave alone", "in_room_exit", At(Room, Series));
            return r;
        }

        /// <summary>An exit out of a running game, on a server that knows both causes.</summary>
        private static string At(string room, string series)
        {
            return OvtExitRule.CauseAtExit(room, series, true, false, true);
        }

        private static void Stay(SelfTestResult r, string what, string leftRoom, string leftSeries, string want,
                                 bool runs = true, bool lost = false, bool knows = true)
        {
            OvtExitRule.NoteOtherLeft(leftRoom, leftSeries);
            Same(r, what, want, OvtExitRule.CauseAtExit(Room, Series, runs, lost, knows));
        }

        private static void Exit(SelfTestResult r, string what, string confirmed, string room, string series, string want)
        {
            OvtExitRule.NoteConfirmedLeave(confirmed);
            Same(r, what, want, At(room, series));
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
