using System;
using System.Collections.Generic;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>Report 483: FfaStartRules (plugin/FfaStartRules.cs), suite
    /// "ffastart". Seat is one client's map handling without the engine, written
    /// from the game's MapManager: a load subscribes the handler once more, and a
    /// scene that has loaded runs every subscribed copy. Harness-only.</summary>
    internal static class FfaStartRulesCases
    {
        internal sealed class SelfTestResult
        {
            internal int Passed;
            internal int Failed;
            internal readonly StringBuilder Report = new StringBuilder();
        }

        private static void Check(SelfTestResult r, string name, bool ok)
        {
            if (ok) r.Passed++;
            else r.Failed++;
            r.Report.Append(ok ? "ok   " : "FAIL ").Append(name).Append('\n');
        }

        private sealed class Seat
        {
            /// <summary>False: what 1.41.0 did, a newer load leaves the waiting
            /// one where it is.</summary>
            internal bool Drops = true;
            /// <summary>The second run of the handler for the current scene is
            /// skipped (MapLoadDuplicateGuard).</summary>
            internal bool Guard;

            internal float Now = 100f;
            internal bool CountHere;
            internal readonly List<string> Ran = new List<string>();
            internal string Current = "last map of game 2";
            /// <summary>The game's readiness token of the current map is the level
            /// that was current before it. Every client must hold the same one, or
            /// the map's moving parts never start.</summary>
            internal string Token;
            private string _level = "last map of game 2";
            internal bool Placed, Died;
            /// <summary>The host named the new game's count early: no load runs for
            /// it, but one that has waited its time out uses it.</summary>
            internal bool Named;

            private readonly FfaStartRules.CountHold _hold = new FfaStartRules.CountHold();
            private readonly List<string> _loading = new List<string>();
            private readonly HashSet<string> _unloaded = new HashSet<string>();
            private int _handlers;
            private int _loadSeq, _lagLoad, _point, _lagPoint;
            private int _usedPoint = -1;
            private bool _lag, _atLoad;
            internal bool Lagged { get { return _lag; } }

            internal void Arrive(string scene)
            {
                string replaced;
                bool runs = _hold.Arrive(scene, CountHere, Now, 2f, out replaced);
                if (replaced != null) _level = replaced;
                if (runs) Run(scene);
            }

            private void Run(string scene)
            {
                Ran.Add(scene);
                _loading.Add(scene);
                _handlers++;
                string dropped = Drops ? _hold.Drop() : null;
                if (dropped != null) _level = dropped;
            }

            /// <summary>One picture: the mod's tick, then the loads end in the
            /// order they were started.</summary>
            internal void Picture(float seconds = 0.016f)
            {
                Now += seconds;
                // 1.41.0 ran the waiting load in the picture its count came in.
                string due = !Drops && CountHere ? _hold.Drop() : _hold.Due(CountHere, Now);
                if (due != null) Run(due);
                var done = new List<string>(_loading);
                _loading.Clear();
                foreach (string scene in done)
                    for (int copies = _handlers; copies > 0; copies--) Loaded(scene);
            }

            private void Loaded(string scene)
            {
                if (Guard && scene == Current) return;
                _handlers--;
                if (_unloaded.Contains(Current)) return;   // the game's handler throws at the destroyed map
                _unloaded.Add(Current);
                _loadSeq++;
                bool again = Drops && FfaStartRules.UsedCountServes(false, 3, _usedPoint, 3, _point);
                if (CountHere || Named)
                {
                    _usedPoint = _point;
                    if (Drops && FfaStartRules.LagEndsAtLoad(_atLoad, _waits != null && _waits != Current)) _lag = false;
                }
                else if (!again)
                {
                    _lag = true;
                    _atLoad = true;
                    _lagLoad = _loadSeq;
                    _lagPoint = _point;
                    if (Drops && FfaStartRules.CallInThrough(3, _waitsPoint, 3, _point, Id(_waits), Id(Current))) _dies = true;
                }
                CountHere = Named = false;
                Token = _level;
                Current = _level = scene;
                if (_waits != scene) return;
                _waits = null;
                Died = _lag && _dies;
                _dies = false;
                _point++;
                Placed = true;
            }

            private string _waits;
            private int _waitsPoint;
            /// <summary>The own death that a client out of the point owes: it is
            /// set at the call-in when the client is out by then.</summary>
            private bool _dies;

            private readonly List<string> _ids = new List<string>();
            private int Id(string scene)
            {
                if (scene == null) return -1;
                if (!_ids.Contains(scene)) _ids.Add(scene);
                return _ids.IndexOf(scene);
            }

            /// <summary>The master's call-in, paired in the picture in which its map
            /// is still loading: the game waits for that map.</summary>
            internal void CallInAhead(string scene)
            {
                if (_lag && !FfaStartRules.LagLoadStands(_atLoad, _lagLoad, _loadSeq)) _lag = false;
                _dies = _lag;
                _waits = scene;
                _waitsPoint = _point;
            }

            /// <summary>The master's call-in for a map, with a valid stamp.</summary>
            internal void CallIn(string scene)
            {
                bool stands = Drops ? FfaStartRules.LagLoadStands(_atLoad, _lagLoad, _loadSeq) : _atLoad && _lagPoint == _point;
                if (_lag && !stands) _lag = false;
                Died = _lag;
                _point++;
                Placed = Current == scene && !_unloaded.Contains(scene);
            }
        }

        /// <summary>One client's count records (FfaLateEntry.OnScale and
        /// ConsumeLoadCount) with the rules' own functions. Released: 1.41.0,
        /// which does not read the mark.</summary>
        private sealed class Counts
        {
            internal bool Released;
            internal bool Out;
            private readonly List<FfaLateRules.ScaleRecord> _held = new List<FfaLateRules.ScaleRecord>();
            private FfaLateRules.ScaleRecord _used;

            internal void Hear(int from, int k, int count, bool early)
            {
                var r = new FfaLateRules.ScaleRecord { Game = 3, K = k, Count = count, From = from, Confirmed = true, Early = early && !Released };
                if (r.Early && !FfaStartRules.EarlyCountKept(_held.Exists(x => x.K == k && !x.Early), _used != null && _used.K == k)) return;
                _held.RemoveAll(x => x.K == k && (!Released || x.From == from));
                _held.Add(r);
                if (_used != null && (Released || FfaStartRules.OtherCountSitsOut(k)) && FfaLateRules.ScaleLate(3, _used.K, _used.Count, r)) Out = true;
            }

            /// <summary>A count that is here before the first grant list: nobody
            /// can judge its sender yet.</summary>
            internal void HearUnjudged(int from, int k, int count)
            {
                _held.RemoveAll(x => x.K == k && x.From == from);
                _held.Add(new FfaLateRules.ScaleRecord { Game = 3, K = k, Count = count, From = from });
            }

            /// <summary>The first grant list is here and names these.</summary>
            internal void Named(params int[] actors)
            {
                Func<int, bool> named = from => Array.IndexOf(actors, from) >= 0;
                if (!Released) { FfaStartRules.ConfirmCounts(_held, named); return; }
                foreach (var x in _held) if (named(x.From)) x.Confirmed = true;
            }

            internal int Load(int k)
            {
                var d = FfaLateRules.ScaleDecision(_held, 3, k, true);
                FfaLateRules.ConsumeScale(_held, 3, k);
                bool refused = d.Why == "conflict" || d.Why == "unconfirmed";
                if (d.Count < 0 && !Released && _used != null && FfaStartRules.UsedCountServes(refused, 3, _used.K, 3, k)) return _used.Count;
                if (d.Count < 0) { _used = null; Out = true; return -1; }
                _used = new FfaLateRules.ScaleRecord { Game = 3, K = k, Count = d.Count, Confirmed = true };
                return d.Count;
            }
        }

        /// <summary>Report 483 on one client: its game 3 has started, the
        /// prompt's load P arrives, then the count and the new game's load S in
        /// one picture.</summary>
        private static Seat Report483(bool drops, bool guard)
        {
            var s = new Seat { Drops = drops, Guard = guard };
            s.Arrive("P");
            for (int i = 0; i < 18; i++) s.Picture();
            s.CountHere = true;
            s.Arrive("S");
            for (int i = 0; i < 200; i++) s.Picture();
            return s;
        }

        /// <summary>A joining client: two loads are held before its own game has
        /// started, the call-in for the second one comes, then its game starts and
        /// the load runs. AtOnce: the left-out load's level is the current one from
        /// then on, also when both name one map. True: the player was placed on a
        /// map that is there.</summary>
        private static bool HeldTwice(string first, string second, bool atOnce, out string token)
        {
            var left = new FfaStartRules.LeftOut();
            string level = "the menu";
            bool mapThere = false, waits = true, placed = false;
            if (left.Skip(first, second) || atOnce) level = first;
            Action look = () => { if (waits && level == second) { waits = false; placed = mapThere; } };
            look();                                     // the call-in, while the load is still held
            token = level;                              // the load runs: the map takes the level before it
            level = second;
            mapThere = true;
            if (left.OwnLevelBefore(second)) token = second;
            look();
            return placed;
        }

        internal static SelfTestResult SelfTest()
        {
            var r = new SelfTestResult();

            var now = Report483(true, false);
            Check(r, "two loads in the wrong order: the one put aside is dropped, only S runs",
                  now.Ran.Count == 1 && now.Ran[0] == "S");
            Check(r, "two loads in the wrong order: S carries the token every other client gives it", now.Token == "P");
            now.CallIn("S");
            Check(r, "two loads in the wrong order: the seat is placed on S", now.Placed && !now.Died);
            now.CountHere = true;
            now.Arrive("N1");
            now.Picture();
            now.CallIn("N1");
            Check(r, "the next point places it too", now.Placed && !now.Died);

            // A joining client holds two loads: the token every other client has, and it is placed.
            string tok;
            Check(r, "two held loads of two maps: placed, with the first one as the level before", HeldTwice("P", "S", false, out tok) && tok == "P");
            Check(r, "two held loads of one map: placed, with the map itself as the level before", HeldTwice("X", "X", false, out tok) && tok == "X");
            Check(r, "control: its level at once lets the call-in through before the map is there", !HeldTwice("X", "X", true, out tok) && tok == "X");
            var lo = new FfaStartRules.LeftOut();
            bool one = !lo.Skip("X", "X") && !lo.OwnLevelBefore("L") && lo.OwnLevelBefore("X") && !lo.OwnLevelBefore("X");
            bool newer = !lo.Skip("X", "X") && lo.Skip("X", "T") && !lo.OwnLevelBefore("X");
            lo.Skip("X", "X");
            lo.Clear();
            Check(r, "a map named twice is known at its own load, once, and not when a newer load took its place or the holds were dropped",
                  one && newer && !lo.OwnLevelBefore("X"));

            // The controls: 1.41.0's order gives the report's picture, and the
            // duplicate guard alone does not mend it.
            var old = Report483(false, false);
            Check(r, "control: 1.41.0 runs P after S", old.Ran.Count == 2 && old.Ran[1] == "P");
            old.CallIn("S");
            Check(r, "control: 1.41.0 leaves the seat unplaced at point 0", !old.Placed);
            Check(r, "control: 1.41.0 lets it die there", old.Died);
            old.CountHere = true;
            old.Arrive("N1");
            old.Picture();
            old.CallIn("N1");
            Check(r, "control: 1.41.0 leaves it unplaced, alive, at point 1", !old.Placed && !old.Died);
            var half = Report483(false, true);
            half.CallIn("S");
            Check(r, "control: the duplicate guard alone ends on the old map P", half.Current == "P" && !half.Placed);

            // Two loads that both have to wait: the newer takes the place, with the token.
            var two = new Seat();
            two.Arrive("P");
            two.Picture();
            two.Arrive("S");
            two.CountHere = true;
            for (int i = 0; i < 20; i++) two.Picture();
            Check(r, "two loads that both wait: only the newer one runs, with the token",
                  two.Ran.Count == 1 && two.Ran[0] == "S" && two.Token == "P");

            // A load alone still waits for its count, and not for ever.
            string gone;
            var alone = new FfaStartRules.CountHold();
            Check(r, "a load without its count waits", !alone.Arrive("A", false, 10f, 2f, out gone) && alone.Scene == "A");
            Check(r, "its count is here: it waits a quarter of a second more, then runs",
                  alone.Due(false, 11f) == null && alone.Due(true, 11f) == null && alone.Due(true, 11.2f) == null && alone.Due(true, 11.25f) == "A");
            Check(r, "it runs once", alone.Due(true, 11.3f) == null);
            alone.Arrive("A", false, 15f, 2f, out gone);
            Check(r, "a count near the end of its wait does not make it longer", alone.Due(true, 16.9f) == null && alone.Due(true, 17f) == "A");
            alone.Arrive("A", false, 20f, 2f, out gone);
            Check(r, "without a count it runs after its wait", alone.Due(false, 21.9f) == null && alone.Due(false, 22f) == "A");
            alone.Arrive("A", false, 30f, 2f, out gone);
            Check(r, "a newer load that has to wait takes its place",
                  !alone.Arrive("B", false, 31f, 2f, out gone) && gone == "A" && alone.Due(false, 32.5f) == null && alone.Due(false, 33f) == "B");
            Check(r, "a load whose count is here runs at once", alone.Arrive("C", true, 40f, 2f, out gone) && alone.Scene == null);
            alone.Arrive("D", false, 50f, 2f, out gone);
            Check(r, "the same load again after its wait runs", !alone.Arrive("D", false, 51f, 2f, out gone) && alone.Arrive("D", false, 52f, 2f, out gone)
                                                                && alone.Scene == null);

            // The count and the new game's load do not come in one picture.
            var split = new Seat();
            split.Arrive("P");
            for (int i = 0; i < 18; i++) split.Picture();
            split.CountHere = true;
            for (int i = 0; i < 6; i++) split.Picture();
            split.Arrive("S");
            for (int i = 0; i < 20; i++) split.Picture();
            split.CallIn("S");
            Check(r, "S 0.1 s behind its count: P does not take that count, only S runs", split.Ran.Count == 1 && split.Ran[0] == "S");
            Check(r, "S 0.1 s behind its count: the seat is placed", split.Placed && !split.Died);
            var wide = new Seat();
            wide.Arrive("P");
            wide.CountHere = true;
            for (int i = 0; i < 30; i++) wide.Picture();
            wide.Arrive("S");
            for (int i = 0; i < 200; i++) wide.Picture();
            wide.CallIn("S");
            Check(r, "S half a second behind its count: P ran with it, S uses the same one", wide.Ran.Count == 2 && wide.Current == "S" && wide.Placed && !wide.Died);
            Check(r, "a used count serves the same point only, and never against a newer one",
                  FfaStartRules.UsedCountServes(false, 3, 0, 3, 0) && !FfaStartRules.UsedCountServes(true, 3, 0, 3, 0)
                  && !FfaStartRules.UsedCountServes(false, 2, 0, 3, 0) && !FfaStartRules.UsedCountServes(false, 3, 1, 3, 0));

            // A load still waits when its point is over; the next point's count is
            // here a second before the next point's load.
            var over = new FfaStartRules.CountHold();
            over.At(3, 1, 60f);
            over.Arrive("L1", false, 60f, 2f, out gone);
            over.At(3, 2, 61.5f);
            Check(r, "the next point's count does not start a load of the point before",
                  over.Due(true, 61.5f) == null && over.Due(true, 61.75f) == null && over.Due(true, 62.5f) == null);
            Check(r, "the next point's load finds its count and drops it", over.Arrive("L2", true, 62.5f, 2f, out gone) && over.Drop() == "L1");
            over.Arrive("L2", false, 70f, 2f, out gone);
            over.At(3, 3, 71f);
            Check(r, "with no newer load it still runs, its wait counted from the new point",
                  over.Due(true, 72.5f) == null && over.Due(true, 73f) == "L2");
            over.Arrive("L3", false, 80f, 2f, out gone);
            over.At(3, 3, 81f);
            Check(r, "control: in its own point the count starts it as before", over.Due(true, 81f) == null && over.Due(true, 81.25f) == "L3");
            over.Arrive("S", false, 90f, 2f, out gone);
            over.At(4, 0, 90.5f);
            Check(r, "a new game's first load that was here before this client started the game: its count starts it as before",
                  over.Due(true, 90.5f) == null && over.Due(true, 90.75f) == "S");

            // The host named the count early, before the prompt's load.
            var named = new Seat { Named = true };
            named.Arrive("P");
            for (int i = 0; i < 18; i++) named.Picture();
            Check(r, "an early count: the prompt's load waits all the same", named.Ran.Count == 0);
            named.CountHere = true;
            named.Arrive("S");
            for (int i = 0; i < 200; i++) named.Picture();
            named.CallIn("S");
            Check(r, "an early count: only S runs, and the seat is placed", named.Ran.Count == 1 && named.Placed && !named.Died && named.Token == "P");
            var left = new Seat { Named = true };
            left.Arrive("P");
            for (int i = 0; i < 200; i++) left.Picture();
            left.CallIn("P");
            Check(r, "an early count, and the host is gone: P runs with it, and the seat plays there", left.Ran.Count == 1 && left.Placed && !left.Died);

            // The count records. Four fighters at the prompt, one leaves before the start.
            Check(r, "the start sends the number named early for its game, and counts when none was",
                  FfaStartRules.FirstMapCount(3, 4, 3, 3) == 4 && FfaStartRules.FirstMapCount(2, 4, 3, 3) == 3 && FfaStartRules.FirstMapCount(0, 0, 3, 3) == 3);
            Check(r, "nothing is named early at the end of game 1", !FfaStartRules.EarlyCountDue(1) && FfaStartRules.EarlyCountDue(2));
            foreach (bool released in new[] { true, false })
            {
                string who = released ? "1.41.0: " : "this version: ";
                var used = new Counts { Released = released };
                used.Hear(1, 0, 4, true);
                bool first = used.Load(0) == 4;
                used.Hear(1, 0, FfaStartRules.FirstMapCount(3, 4, 3, 3), false);
                Check(r, who + "a fighter leaves after the early count was used: nobody sits out", first && used.Load(0) == 4 && !used.Out);
                var held = new Counts { Released = released };
                held.Hear(1, 0, 4, true);
                held.Hear(2, 0, FfaStartRules.FirstMapCount(3, 4, 3, 3), false);
                Check(r, who + "the host leaves and the next one is of this version: the two counts agree", held.Load(0) == 4 && !held.Out);
            }
            var left0 = new Counts { Released = true };
            left0.Hear(1, 0, 4, true);
            left0.Hear(2, 0, 3, false);
            Check(r, "known and left: the next host is on 1.41.0 and counts anew, a 1.41.0 client sits point 0 out", left0.Load(0) == -1 && left0.Out);
            var anew = new Counts();
            anew.Hear(1, 0, 4, true);
            bool ran = anew.Load(0) == 4;
            anew.Hear(2, 0, 3, false);
            Check(r, "the same on this version, the early count already used: the start's load takes the new one", ran && !anew.Out && anew.Load(0) == 3 && !anew.Out);
            var late = new Counts();
            late.Hear(2, 0, 3, false);
            late.Hear(1, 0, 4, true);
            Check(r, "an early count behind the start's own is not kept", late.Load(0) == 3 && !late.Out);
            late.Hear(1, 0, 4, true);
            Check(r, "nor after a load used that one", !late.Out && late.Load(0) == 3);
            var hosts = new Counts();
            hosts.Hear(1, 0, 4, false);
            hosts.Hear(2, 0, 3, false);
            Check(r, "two hosts' own counts for one point: the newer one, and nobody sits out", hosts.Load(0) == 3 && !hosts.Out);
            // The same two counts, both here before the first grant list.
            foreach (bool released in new[] { true, false })
            {
                var early2 = new Counts { Released = released };
                early2.HearUnjudged(1, 0, 5);
                early2.HearUnjudged(2, 0, 4);
                early2.Named(1, 2);
                int took = early2.Load(0);
                Check(r, released ? "control: 1.41.0 holds two hosts' counts from before the list and sits point 0 out"
                                  : "two hosts' counts from before the list: the newer one, and nobody sits out",
                      released ? took == -1 && early2.Out : took == 4 && !early2.Out);
            }
            var other = new Counts();
            other.HearUnjudged(1, 0, 5);
            other.HearUnjudged(2, 0, 4);
            other.HearUnjudged(1, 1, 6);
            other.Named(1);
            Check(r, "a newer count of a sender that the list does not name takes nothing away, nor does one of another point",
                  other.Load(0) == 5 && !other.Out && other.Load(1) == 6 && !other.Out);
            var ahead = new Counts();
            ahead.Hear(1, 0, 4, false);
            ahead.Load(0);
            ahead.Hear(1, 1, 5, false);
            Check(r, "the count of the next point is here: point 0's second load still uses point 0's, and the next keeps its own",
                  ahead.Load(0) == 4 && !ahead.Out && ahead.Load(1) == 5 && !ahead.Out);
            ahead.Hear(2, 1, 4, false);
            Check(r, "after point 0 a count that differs from the used one still sits the point out", ahead.Out);

            // Sitting out: a bad load, then a good one.
            var behind = new Seat();
            behind.Arrive("P");
            behind.Picture(2.1f);
            behind.CountHere = true;
            behind.Arrive("S");
            behind.CallInAhead("S");
            bool stood = behind.Lagged;
            behind.Picture();
            Check(r, "the call-in is paired while its good map still loads: the state ends at that load", stood && behind.Placed && !behind.Died);
            Check(r, "without such a call-in, or when it did not begin at a load, a load ends nothing",
                  !FfaStartRules.LagEndsAtLoad(true, false) && !FfaStartRules.LagEndsAtLoad(false, true));
            // The other order: the call-in is through, then the load gives up its wait.
            foreach (bool drops in new[] { false, true })
            {
                var given = new Seat { Drops = drops };
                given.Arrive("S");
                given.CallInAhead("S");
                bool played = !given.Lagged;
                given.Picture(2.1f);
                Check(r, drops ? "the call-in is through while its map waits for a count that never comes: out of the point, the own player dies"
                               : "control: 1.41.0 leaves that player alive on a map of another size",
                      played && given.Lagged && given.Placed && given.Died == drops);
            }
            Check(r, "a call-in of another point or game, one that has not run, or one whose map is there: no death at the load",
                  FfaStartRules.CallInThrough(3, 1, 3, 1, 7, 8) && !FfaStartRules.CallInThrough(3, 1, 3, 1, -1, 8)
                  && !FfaStartRules.CallInThrough(2, 1, 3, 1, 7, 8) && !FfaStartRules.CallInThrough(3, 0, 3, 1, 7, 8)
                  && !FfaStartRules.CallInThrough(3, 1, 3, 1, 8, 8));
            var slow = new Seat();
            slow.Arrive("P");
            slow.Picture(2.1f);
            Check(r, "the prompt's load without a count: the seat sits out", slow.Lagged && slow.Current == "P");
            slow.CountHere = true;
            slow.Arrive("S");
            slow.Picture();
            slow.CallIn("S");
            Check(r, "the new game's own load was good: it plays point 0", slow.Placed && !slow.Died);
            var bad = new Seat();
            bad.Arrive("S");
            bad.Picture(2.1f);
            bad.CallIn("S");
            Check(r, "the load of this very point was the bad one: it sits the point out", bad.Died);
            Check(r, "a state that did not begin at a load ends at a paired call-in", !FfaStartRules.LagLoadStands(false, 4, 4));
            Check(r, "it ended at point 0's own call-in: a game is named that no seat is in", FfaStartRules.LagGameSaid(3, 0) == -1);
            string said = FfaLateRules.LagValue("1a2b3c4d", FfaStartRules.LagGameSaid(3, 0), 0);
            bool read = false;
            for (int k = 0; k < 40; k++)
                read |= FfaLateRules.LagNames(said, "1a2b3c4d", 0, k) || FfaLateRules.LagNames(said, "1a2b3c4d", 3, k);
            Check(r, "nobody reads it as sitting out: not in the running game, not a late joiner whose game is still 0", !read);
            Check(r, "control: the game itself is read so at point 0", FfaLateRules.LagNames(FfaLateRules.LagValue("1a2b3c4d", 3, 0), "1a2b3c4d", 3, 0));
            Check(r, "at a later point the game stays named", FfaStartRules.LagGameSaid(3, 4) == 3);

            // The beat and the receipts, against the server's rule: a census less
            // than 5 s after the last one it took is refused.
            Check(r, "the beat stays above the server's period and under its freshness", FfaStartRules.BeatS >= 5.4f && FfaStartRules.BeatS < 6f);
            Check(r, "no refusal in 10 minutes with 0.4 s of jitter", Refused(FfaStartRules.BeatS, 0.4f) == 0);
            Check(r, "control: a 5 s beat is refused with the same jitter", Refused(5f, 0.4f) > 20);
            Check(r, "after a refusal the census is sent again after a second", FfaStartRules.CensusWaitS(1, 0) == 1f);
            Check(r, "or after the answer's own wait", FfaStartRules.CensusWaitS(1, 4) == 4f && FfaStartRules.CensusWaitS(1, 900) == 30f);
            Check(r, "refused again: back to the beat", FfaStartRules.CensusWaitS(2, 0) == 5.5f && FfaStartRules.CensusWaitS(9, 7) == 7f);
            Check(r, "taken: the beat", FfaStartRules.CensusWaitS(0, 0) == 5.5f);
            float worst = 0f;
            for (int i = 1; i <= 11; i++) worst = Math.Max(worst, LongestGap(i * 0.5f, true));
            Check(r, "a call-in at any time between two beats: the server's last census stays fresh", worst < 6f);
            Check(r, "control: a call-in that posts at once 1 s after a beat makes it over 7 s old", LongestGap(1f, false) > 7f);
            Check(r, "control: 3.8 s after a beat, over 10 s", LongestGap(3.8f, false) > 10f);
            Check(r, "without a beat of its own a call-in always posts", FfaStartRules.CallInSends(false, false));
            Check(r, "a post keeps the next one back until its timeout is over",
                  FfaStartRules.InFlight(true, 0f) && FfaStartRules.InFlight(true, 4.5f) && !FfaStartRules.InFlight(false, 0f));
            Check(r, "a post that never called back does not keep it back for good", !FfaStartRules.InFlight(true, FfaStartRules.LostS));
            object host = new object();
            Check(r, "a loop runs on its own host only, and not after that host is gone",
                  FfaStartRules.LoopRuns(host, host) && !FfaStartRules.LoopRuns(host, new object()) && !FfaStartRules.LoopRuns(null, host));
            Check(r, "a receipt tries again after a 429", !FfaStartRules.ReceiptFinal(429));
            Check(r, "a receipt ends at any other 4xx, and not at a 503 or a lost answer",
                  FfaStartRules.ReceiptFinal(400) && FfaStartRules.ReceiptFinal(404) && FfaStartRules.ReceiptFinal(422)
                  && !FfaStartRules.ReceiptFinal(503) && !FfaStartRules.ReceiptFinal(-1));
            Check(r, "its wait is the answer's, else a second",
                  FfaStartRules.ReceiptWaitS(429, 3) == 3f && FfaStartRules.ReceiptWaitS(429, 0) == 1f
                  && FfaStartRules.ReceiptWaitS(429, 900) == 30f && FfaStartRules.ReceiptWaitS(503, 9) == 1f);
            Check(r, "Retry-After is read from the end of the answer's text",
                  FfaStartRules.RetryAfterS("HTTP 429: {\"detail\":\"x\"}\nRetry-After: 7") == 7
                  && FfaStartRules.RetryAfterS("HTTP 429: {\"detail\":\"Retry-After: 7\"}") == 0
                  && FfaStartRules.RetryAfterS("HTTP 429: x\nRetry-After: soon") == 0 && FfaStartRules.RetryAfterS(null) == 0);

            // A released client (1.41.0) under a host that names the next count
            // before the prompt's load as well.
            var spared = new Seat { Drops = false };
            spared.CountHere = true;
            spared.Arrive("P");
            for (int i = 0; i < 18; i++) spared.Picture();
            Check(r, "an early count: 1.41.0 runs the prompt's load in its turn", spared.Ran.Count == 1 && spared.Current == "P" && !spared.Lagged);
            spared.CountHere = true;
            spared.Arrive("S");
            for (int i = 0; i < 200; i++) spared.Picture();
            spared.CallIn("S");
            Check(r, "an early count: 1.41.0 is placed on S, with the common token", spared.Placed && !spared.Died && spared.Token == "P");
            return r;
        }

        /// <summary>A granted seat of a readmission lobby, 40 s from a census the
        /// server took, with one call-in `at` seconds after it (0.05 s each way):
        /// the longest time between two censuses taken. `rule` false: the call-in
        /// posts whether the beat is due or not.</summary>
        private static float LongestGap(float at, bool rule)
        {
            const float Way = 0.05f;
            float from = 0f, wait = FfaStartRules.BeatS, taken = Way, longest = 0f;
            int refused = 0;
            bool called = false;
            for (int i = 0; i < 4000; i++)
            {
                float t = i * 0.01f;
                bool due = t - from >= wait;
                bool callIn = !called && t >= at;
                if (callIn) called = true;
                if (!due && !(callIn && (!rule || FfaStartRules.CallInSends(true, due)))) continue;
                float got = t + Way;
                if (got - taken < 5f)
                {
                    refused++;
                    from = got + Way;
                    wait = FfaStartRules.CensusWaitS(refused, 0);
                    continue;
                }
                longest = Math.Max(longest, got - taken);
                taken = got;
                refused = 0;
                from = t;
                wait = FfaStartRules.BeatS;
            }
            return longest;
        }

        /// <summary>How many of 10 minutes' censuses the server refuses when every
        /// second one is `jitter` seconds longer on its way.</summary>
        private static int Refused(float beat, float jitter)
        {
            int refused = 0;
            float taken = -100f;
            for (int i = 0; i * beat < 600f; i++)
            {
                float at = i * beat + (i % 2 == 0 ? jitter : 0f);
                if (at - taken < 5f) refused++;
                else taken = at;
            }
            return refused;
        }
    }
}
