using System;
using System.Collections;
using System.Collections.Generic;

namespace CompetitiveRounds
{
    /// <summary>
    /// Runs one coroutine for another that waits for it, so that a fault inside does
    /// not leave the waiting one standing for ever. The parts nested in it are stepped
    /// here too, on a stack: a part handed to Unity that throws there never comes back.
    /// What Unity itself has to wait for (null, a YieldInstruction, a Coroutine, a
    /// CustomYieldInstruction) is handed on as it is.
    ///
    /// Free of Unity, Photon and BepInEx: tools/client-rules-harness executes it
    /// (suite "guardedsteps").
    /// </summary>
    internal static class GuardedSteps
    {
        /// <summary>isWait: whether an enumerator is one of the engine's own waits
        /// and is not to be stepped. failed: told once, with what was thrown; the
        /// whole run is over then, and the caller goes on with its next line.</summary>
        internal static IEnumerator Run(IEnumerator steps, Func<object, bool> isWait, Action<Exception> failed)
        {
            var stack = new List<IEnumerator> { steps };
            while (stack.Count > 0)
            {
                var top = stack[stack.Count - 1];
                object now = null;
                bool more = false;
                Exception fault = null;
                try
                {
                    more = top.MoveNext();
                    if (more) now = top.Current;
                }
                catch (Exception ex) { fault = ex; }
                if (fault != null)
                {
                    // The parts around the one that threw are left where they stand;
                    // what they have to put back in a `finally` runs now.
                    for (int i = stack.Count - 2; i >= 0; i--)
                        try { (stack[i] as IDisposable)?.Dispose(); } catch { }
                    try { failed(fault); } catch { }
                    yield break;
                }
                if (!more) { stack.RemoveAt(stack.Count - 1); continue; }
                var part = now as IEnumerator;
                if (part != null && !isWait(now)) { stack.Add(part); continue; }
                yield return now;
            }
        }
    }
}
