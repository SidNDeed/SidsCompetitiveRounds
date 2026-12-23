using System;
using System.Collections;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>Suite "guardedsteps": a fault in a pick phase does not stop the coroutine that waits for it.</summary>
    internal static class GuardedStepsCases
    {
        internal sealed class SelfTestResult
        {
            internal int Passed;
            internal int Failed;
            internal readonly StringBuilder Report = new StringBuilder();
        }

        /// <summary>Stands for one of the engine's realtime waits: an enumerator that
        /// only the engine may step.</summary>
        private sealed class EngineWait : IEnumerator
        {
            internal int Stepped;
            public object Current { get { return null; } }
            public bool MoveNext() { Stepped++; return Stepped < 3; }
            public void Reset() { }
        }

        private static readonly EngineWait Wait = new EngineWait();

        /// <summary>A pick phase: the screen opens, one nested part a card, the screen
        /// closes. throwAt: "-" nowhere, "phase", "card", "deep" (a part in the part).</summary>
        private static IEnumerator Phase(StringBuilder log, string throwAt)
        {
            log.Append("open ");
            yield return null;
            if (throwAt == "phase") throw new InvalidOperationException();
            try
            {
                yield return Card(log, throwAt);
                yield return Card(log, "-");
            }
            finally { log.Append("left "); }
            log.Append("close ");
        }

        private static IEnumerator Card(StringBuilder log, string throwAt)
        {
            yield return Wait;
            if (throwAt == "card") throw new InvalidOperationException();
            yield return Deep(throwAt);
            log.Append("card ");
        }

        private static IEnumerator Deep(string throwAt)
        {
            yield return "one frame";
            if (throwAt == "deep") throw new InvalidOperationException();
        }

        /// <summary>The coroutine around it, as FfaTransition and FfaDoStartGame have it:
        /// `phases` pick phases one after another, the first with the fault, then the
        /// map and the fight. Steps it as the engine does and counts what the engine
        /// was given to wait for.</summary>
        private static string Around(int phases, string throwAt)
        {
            var log = new StringBuilder();
            int waits = 0, frames = 0;
            Wait.Stepped = 0;
            for (int i = 0; i < phases; i++)
            {
                var run = GuardedSteps.Run(Phase(log, i == 0 ? throwAt : "-"), o => o is EngineWait,
                                           ex => log.Append("ended(").Append(ex.GetType().Name).Append(") "));
                while (run.MoveNext())
                {
                    if (run.Current is EngineWait) waits++;
                    else if (run.Current is IEnumerator) return "a part of ours was handed to the engine";
                    else frames++;
                }
            }
            return log + "map fight | waits " + waits + " frames " + frames + " stepped " + Wait.Stepped;
        }

        private static void Is(SelfTestResult r, string name, string got, string want)
        {
            bool ok = got == want;
            if (ok) r.Passed++; else r.Failed++;
            r.Report.Append(ok ? "PASS | " : "FAIL | ").Append(name).Append(": want '").Append(want)
                    .Append("', got '").Append(got).Append("'\n");
        }

        internal static SelfTestResult SelfTest()
        {
            var r = new SelfTestResult();
            Is(r, "no fault: every step in its order, the waits handed on", Around(1, "-"),
               "open card card left close map fight | waits 2 frames 3 stepped 0");
            Is(r, "a fault in the phase itself", Around(1, "phase"),
               "open ended(InvalidOperationException) map fight | waits 0 frames 1 stepped 0");
            Is(r, "a fault in a nested part", Around(1, "card"),
               "open left ended(InvalidOperationException) map fight | waits 1 frames 1 stepped 0");
            Is(r, "a fault in a part of a part", Around(1, "deep"),
               "open left ended(InvalidOperationException) map fight | waits 1 frames 2 stepped 0");
            Is(r, "the opening draw: the second phase runs after a fault in the first", Around(2, "card"),
               "open left ended(InvalidOperationException) open card card left close map fight | waits 3 frames 4 stepped 0");
            string thrown = "none";
            try
            {
                var run = GuardedSteps.Run(Phase(new StringBuilder(), "phase"), o => false, ex => { throw new FormatException(); });
                while (run.MoveNext()) { }
            }
            catch (Exception ex) { thrown = ex.GetType().Name; }
            Is(r, "a fault while the phase is being ended stops nothing either", thrown, "none");
            return r;
        }
    }
}
