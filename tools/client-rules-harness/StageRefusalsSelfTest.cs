using System;
using System.Collections.Generic;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>Suite "stagerefusals": what the stagers say in a room (the real
    /// StageRefusals), and a MODEL of the fence before a join and of the tick. The
    /// model shows what must follow from the order of the calls; that the game's
    /// fence has that order is read by test_stage_capability_client.py, and that
    /// Photon sends the staged properties with the join is shown by neither.</summary>
    internal static class StageRefusalsCases
    {
        internal sealed class SelfTestResult
        {
            internal int Passed;
            internal int Failed;
            internal readonly StringBuilder Report = new StringBuilder();
        }

        private const int Ticks = 1000;
        private static readonly string[] Five = { "poison", "grow", "saw", "dc", "weapon" };

        internal static SelfTestResult SelfTest()
        {
            var r = new SelfTestResult();

            // A thousand ticks in one room: one line, then the count, then nothing.
            var s = new StageRefusals("[T]", "the thing");
            string first = s.InRoom("a");
            Check(r, "the first refusal is said", first != null);
            Check(r, "it names the stager and what is missing",
                  first != null && first.StartsWith("[T] ") && first.Contains("this PC has the thing."));
            Check(r, "it says that the next one has it", first != null && first.Contains("the next one has it again"));
            Eq(r, "no more lines in that room", 0, Lines(() => s.InRoom("a"), Ticks - 1));
            Eq(r, "the count when the room is left", "[T] that room is left; staging was refused 1000 times in it.", s.Left());
            Eq(r, "nothing more outside a room", 0, Lines(s.Left, Ticks));

            // Two rooms, one directly after the other.
            s = new StageRefusals("[T]", "the thing");
            s.InRoom("a"); s.InRoom("a"); s.InRoom("a");
            string second = s.InRoom("b");
            Check(r, "another room is a new stay", second != null);
            Check(r, "it carries the count of the room before", second != null && second.EndsWith("(Refused 3 times in the room before.)"));
            Eq(r, "no more lines in the second room", 0, Lines(() => s.InRoom("b"), 1));
            Eq(r, "the second room has its own count", "[T] that room is left; staging was refused 2 times in it.", s.Left());

            // Out and in again: the same name is a new stay.
            string again = s.InRoom("b");
            Check(r, "in again: said again", again != null);
            Check(r, "in again: no count of a room before", again != null && !again.Contains("before.)"));
            Eq(r, "in again: counted from one", "[T] that room is left; staging was refused 1 time in it.", s.Left());

            // A room whose name could not be read is a room.
            Check(r, "no name: said", s.InRoom(null) != null);
            Eq(r, "no name: said once", 0, Lines(() => s.InRoom(null), Ticks));
            Check(r, "no name: counted", s.Left() != null);

            // Never refused: nothing to say.
            Eq(r, "never refused: silent", 0, Lines(new StageRefusals("[T]", "x").Left, Ticks));

            // MODEL. The verdict is in, no tick has come yet, and a room is joined.
            var seat = new Seat(Five, true);
            seat.Verdict = true;
            Eq(r, "join before the first tick after the verdict: all five", "poison,grow,saw,dc,weapon", seat.Join("a"));
            seat.Tick(Ticks);
            Eq(r, "and no line in that room", 0, seat.Lines.Count);

            // The same start with poison left out of the fence: the fault itself.
            seat = new Seat(new[] { "grow", "saw", "dc", "weapon" }, true);
            seat.Verdict = true;
            Eq(r, "control, poison not in the fence: four", "grow,saw,dc,weapon", seat.Join("a"));
            seat.Tick(Ticks);
            Eq(r, "control, poison not in the fence: one line", 1, seat.Lines.Count);

            // A join before the verdict: this room without them, the next one with.
            seat = new Seat(Five, true);
            Eq(r, "join before the verdict: none", "", seat.Join("a"));
            seat.Tick(5);
            Eq(r, "nothing is refused before the verdict", 0, seat.Lines.Count);
            seat.Verdict = true;
            seat.Tick(Ticks);
            Eq(r, "after it one line of each stager", 5, seat.Lines.Count);
            seat.Leave();
            seat.Tick(Ticks);
            Eq(r, "after the room one count of each", 10, seat.Lines.Count);
            Eq(r, "the next room has all five", "poison,grow,saw,dc,weapon", seat.Join("b"));
            seat.Tick(Ticks);
            Eq(r, "a staged stager says no more", 10, seat.Lines.Count);

            // One stager throws at its call.
            seat = new Seat(Five, true) { Throws = "saw" };
            seat.Verdict = true;
            Eq(r, "one throws, each has its own try: four", "poison,grow,dc,weapon", seat.Join("a"));
            seat = new Seat(Five, false) { Throws = "saw" };
            seat.Verdict = true;
            Eq(r, "control, one try for all: those behind it are missing", "poison,grow", seat.Join("a"));
            return r;
        }

        /// <summary>One seat: a stager is staged outside a room after the verdict, and
        /// a join carries what is staged at that moment.</summary>
        private sealed class Seat
        {
            internal bool Verdict;
            internal string Throws;
            internal readonly List<string> Lines = new List<string>();
            private readonly string[] _fence;
            private readonly bool _ownTry;
            private readonly List<string> _staged = new List<string>();
            private readonly Dictionary<string, StageRefusals> _says = new Dictionary<string, StageRefusals>();
            private string _room;

            internal Seat(string[] fence, bool ownTry)
            {
                _fence = fence;
                _ownTry = ownTry;
                foreach (string n in Five) _says[n] = new StageRefusals("[" + n + "]", n);
            }

            internal string Join(string room)
            {
                try
                {
                    foreach (string n in _fence)
                    {
                        try { Stage(n); }
                        catch (InvalidOperationException) { if (!_ownTry) throw; }
                    }
                }
                catch (InvalidOperationException) { }
                string carried = string.Join(",", _staged.ToArray());
                _room = room;
                return carried;
            }

            internal void Leave() { _room = null; }

            internal void Tick(int times)
            {
                for (int i = 0; i < times; i++)
                    foreach (string n in Five) Stage(n);
            }

            private void Stage(string n)
            {
                if (n == Throws) throw new InvalidOperationException(n);
                if (_staged.Contains(n) || !Verdict) return;
                string line = _room != null ? _says[n].InRoom(_room) : _says[n].Left();
                if (line != null) Lines.Add(line);
                if (_room == null) _staged.Add(n);
            }
        }

        private static int Lines(Func<string> call, int times)
        {
            int n = 0;
            for (int i = 0; i < times; i++) if (call() != null) n++;
            return n;
        }

        private static void Eq(SelfTestResult r, string what, object want, object got)
        {
            bool ok = Equals(want, got);
            Check(r, ok ? what : what + ": want '" + want + "', got '" + got + "'", ok);
        }

        private static void Check(SelfTestResult r, string what, bool ok)
        {
            if (ok) r.Passed++; else r.Failed++;
            r.Report.Append(ok ? "PASS | " : "FAIL | ").Append(what).Append('\n');
        }
    }
}
