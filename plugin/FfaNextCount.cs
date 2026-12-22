using HarmonyLib;

namespace CompetitiveRounds
{
    /// <summary>Report 483, the host's half. The base game's GameOverRematch opens
    /// the "Rematch?" prompt and then loads the next map (GM_ArmsRace :341, :342).
    /// From the second rematch of a sitting on, another client can have begun its
    /// next game before that load reaches it. It then asks for the count of the
    /// new game's first map, which the host sent only with the load after this
    /// one; a released client (1.41.0) puts the prompt's load aside and runs it
    /// after the new game's own, and its seat is never placed. So the host names
    /// that count before the prompt's load as well: that client finds what it asks
    /// for and runs the load in its turn. The new game's start sends the count
    /// again, as it always did.
    /// The early count carries a mark that 1.41.0 does not read. A client that
    /// knows the mark lets the prompt's load wait all the same, because the new
    /// game's own load drops it; it uses the early count only when that load has
    /// waited its time out (FfaLateEntry.OnScale, HasLoadRecord).
    /// The start sends the same number again even when a player left in between,
    /// and so does a host of this version that takes over (FirstMapCount). Left:
    /// this host leaves between the two and the next host is on 1.41.0. That one
    /// counts anew, and a 1.41.0 client that holds both numbers sits point 0 out.
    /// At the end of game 1 nothing is named (EarlyCountDue).
    /// The prompt's load itself stays: if the host is gone before it starts the
    /// new game, that map is the one the others play on.</summary>
    [HarmonyPatch(typeof(GM_ArmsRace), "GameOverRematch")]
    internal static class FfaNextCount_Patch
    {
        private static void Prefix()
        {
            try
            {
                if (!FfaMode.EngineActive() || !FfaAssembly.SittingGated() || !FfaLateEntry.MasterMaySend()) return;
                if (!FfaStartRules.EarlyCountDue(FfaMode.GameNumber)) return;
                // Counted as FfaMapScale.MasterPublishCount counts at the start.
                int n = 0;
                var kept = RoomActors.KeptPlayers();
                if (kept != null)
                    foreach (var p in kept)
                        if (p != null && p.gameObject != null) n++;
                if (n == 0) n = RoomActors.ActiveFighterCount();
                if (n < 2) n = 2;
                n = FfaLateEntry.FirstMapCount(FfaMode.GameNumber + 1, n);
                if (FfaLateEntry.RaiseNextCount(n)) FfaAssembly.StartLine("next_count", "count=" + n);
            }
            catch { }
        }
    }
}
