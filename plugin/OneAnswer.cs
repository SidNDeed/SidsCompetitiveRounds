using System;

namespace CompetitiveRounds
{
    /// <summary>
    /// A question has one answer. The callback this hands out passes the first
    /// answer on and no other, and what the asker's own code throws while it takes
    /// the answer stays with the asker: it is told to `threw` and does not come back
    /// into the reading of the answer, where it was taken for an answer that could
    /// not be read, and the asker was then told "no".
    ///
    /// Free of Unity, Photon and BepInEx: tools/client-rules-harness executes it
    /// (suite "oneanswer").
    /// </summary>
    internal static class OneAnswer
    {
        internal static Action<bool> Of(Action<bool> callback, Action<Exception> threw)
        {
            bool given = false;
            return answer =>
            {
                if (given) return;
                given = true;
                try { callback(answer); }
                catch (Exception ex) { threw(ex); }
            };
        }
    }
}
