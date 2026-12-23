using System.Text;

namespace CompetitiveRounds
{
    /// <summary>The harness's cases over plugin/HostRoomRules.cs, suite "hostroom". The seat
    /// below is the game's own way into a room without the engine: Photon's offline mode, its
    /// room, and the flag "connected" that both raise. "Before" is that way without the rule.
    /// The bound is written out here as a number, not read from the rule.</summary>
    internal static class HostRoomCases
    {
        internal sealed class Result
        {
            internal int Run, Fail;
            internal readonly StringBuilder Report = new StringBuilder();
        }

        private static void Eq(Result res, string name, object got, object want)
        {
            bool ok = got.ToString() == want.ToString();
            res.Run++;
            if (!ok) res.Fail++;
            res.Report.Append(ok ? "PASS " : "FAIL ").Append(name).Append(" got=").Append(got)
               .Append(ok ? "" : ", want " + want).Append('\n');
        }

        private enum On { Nothing, NameServer, Master }

        private sealed class Seat
        {
            internal bool Flag, Offline, OfflineRoom, Rule = true;
            internal On Server = On.Nothing;

            internal Seat GoOffline() { Offline = true; Flag = true; OfflineRoom = true; return this; }
            internal Seat LeaveOfflineRoom() { OfflineRoom = false; Flag = false; Flag = true; return this; }
            /// <summary>The menu's own way back online: leaves the room, then ends offline mode.</summary>
            internal Seat GoOnline() { LeaveOfflineRoom(); Offline = false; return this; }
            internal Seat Connected() { Server = On.Master; Flag = true; return this; }
            internal Seat Lost() { Server = On.Nothing; return this; }

            /// <summary>WaitForConnect and what comes after it: where the room is asked for.</summary>
            internal string Host()
            {
                if (Rule && Flag && !ConnectFlagRules.Holds(Offline, Offline || Server == On.Master, Offline || Server == On.Master)) Flag = false;
                if (Server != On.Master || Offline)
                {
                    if (Offline) { Offline = false; if (OfflineRoom) { OfflineRoom = false; Flag = false; } }
                    Server = On.NameServer;
                }
                if (!Flag) Connected();        // the wait lasts until the master server answers
                return Server == On.Master ? "room" : "asked on the name server";
            }
        }

        internal static Result SelfTest()
        {
            var res = new Result();

            Eq(res, "flag: on the master server it holds", ConnectFlagRules.Holds(false, true, true), true);
            Eq(res, "flag: in offline mode it does not", ConnectFlagRules.Holds(true, true, true), false);
            Eq(res, "flag: on the name server or in a room's server it does not", ConnectFlagRules.Holds(false, false, true), false);
            Eq(res, "flag: on a connection that is going down it does not", ConnectFlagRules.Holds(false, true, false), false);

            Eq(res, "host: before: offline room left", new Seat { Rule = false }.GoOffline().LeaveOfflineRoom().Host(), "asked on the name server");
            Eq(res, "host: before: back online by the menu", new Seat { Rule = false }.GoOffline().GoOnline().Host(), "asked on the name server");
            Eq(res, "host: before: still in the offline room", new Seat { Rule = false }.GoOffline().Host(), "room");
            Eq(res, "host: offline room left", new Seat().GoOffline().LeaveOfflineRoom().Host(), "room");
            Eq(res, "host: back online by the menu", new Seat().GoOffline().GoOnline().Host(), "room");
            Eq(res, "host: still in the offline room", new Seat().GoOffline().Host(), "room");
            Eq(res, "host: from a fresh start", new Seat().Host(), "room");
            Eq(res, "host: already on the master server", new Seat().Connected().Host(), "room");
            Eq(res, "host: the connection was lost", new Seat().Connected().Lost().Host(), "room");

            Eq(res, "code: told when its room is entered", Told("UABCDE", "UABCDE", false), "True, waits False");
            Eq(res, "code: another room tells nothing", Told("UABCDE", "ranked_1", false), "False, waits False");
            Eq(res, "code: an offline room tells nothing", Told("UABCDE", "UABCDE", true), "False, waits False");
            Eq(res, "code: no code, nothing told", Told(null, null, false), "False, waits False");
            Eq(res, "code: a room entered twice is told once", Twice(), "True,False");
            Eq(res, "code: no room, over at 20 s and once", Overs(), "at 20s, 1 time");
            Eq(res, "code: refused, then nothing is left to be over", Refused(false), "True,False,False");
            Eq(res, "code: refused on the way to a match ends it without a word", Refused(true), "False,False,False");
            Eq(res, "code: a new code starts its own time", Again(), "False,True");
            Eq(res, "code: a player on the way to a match ends it without a word", Left(), "False, waits False, False");
            return res;
        }

        private static string Told(string code, string room, bool offline)
        {
            var w = new HostCodeWait();
            w.Shown(code, 10f);
            bool told = w.Entered(room, offline);
            return told + ", waits " + (w.Code != null);
        }

        private static string Twice()
        {
            var w = new HostCodeWait();
            w.Shown("UABCDE", 10f);
            return w.Entered("UABCDE", false) + "," + w.Entered("UABCDE", false);
        }

        private static string Overs()
        {
            var w = new HostCodeWait();
            w.Shown("-ABCDE", 100f);
            int n = 0, at = -1;
            for (int s = 0; s <= 90; s++)
                if (w.Over(100f + s, false)) { n++; if (at < 0) at = s; }
            return "at " + at + "s, " + n + " time";
        }

        private static string Refused(bool leaving)
        {
            var w = new HostCodeWait();
            w.Shown("-ABCDE", 100f);
            return w.Drop(leaving) + "," + w.Drop(false) + "," + w.Over(500f, false);
        }

        /// <summary>A match is found 15 s after the code; the time of the code runs out later.</summary>
        private static string Left()
        {
            var w = new HostCodeWait();
            w.Shown("UABCDE", 100f);
            bool over = w.Over(115f, true);
            return over + ", waits " + (w.Code != null) + ", " + w.Over(125f, false);
        }

        private static string Again()
        {
            var w = new HostCodeWait();
            w.Shown("UABCDE", 100f);
            w.Shown("UFGHIJ", 115f);
            return w.Over(125f, false) + "," + w.Over(135f, false);
        }
    }
}
