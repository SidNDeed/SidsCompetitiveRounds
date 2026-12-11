using System;
using System.Globalization;
using HarmonyLib;
using UnityEngine;

namespace CompetitiveRounds
{
    /// <summary>Bug 466: "Abyssal went past/through the card pick phase (didn't
    /// reset properly)".
    ///
    /// VANILLA (AbyssalCountdown.cs, decompile). The card's only reset,
    /// <c>ResetStuff</c>, rides <c>HealthHandler.reviveAction</c>. The round
    /// flow revives AFTER the pick (GM_ArmsRace.RoundTransition: pick loop, then
    /// CallInNewMapAndMovePlayers, then RevivePlayers). A holder who ends the
    /// round alive in Abyssal form therefore keeps that form through the whole
    /// pick: its abyssalObjects stay active, and its auto-block keeps firing
    /// every block trigger it owns. The 466 log shows exactly that:
    /// "PICK PHASE", then the Teleport card's "TeleportCount" climbing from 28
    /// to 221 through the pick. The form's own Update is frozen meanwhile
    /// (it returns early while the body is not simulated), so nothing ends it
    /// until the revive.
    ///
    /// THE FIX. Run the card's own reset as soon as the point or round is
    /// decided: in a postfix on RPCA_NextRound, only when vanilla accepted the
    /// RPC (isTransitioning went from false to true; vanilla ignores a repeat,
    /// and FfaMode's replacement leaves it untouched, so FFA is unaffected).
    /// It runs on every replica, as the revive's reset does.
    ///
    /// WHY THIS IS NOT GATED ON THE WHOLE ROOM RUNNING THE MOD. The revive still
    /// runs the same reset after the pick, and ResetStuff called on a body
    /// already out of the form only zeroes its counters. Health ends where it
    /// would anyway: the revive sets health to MaxHealth, and MaxHealth is
    /// divided back by the same hpMultiplier either way. Bodies are not
    /// simulated during the transition, and MovePlayers places them again.
    /// What changes is only the stretch between the round's end and the revive.
    /// In that stretch no combat runs, and the form's effects no longer play
    /// through the pick.</summary>
    [HarmonyPatch(typeof(GM_ArmsRace), "RPCA_NextRound")]
    internal static class AbyssalRoundResetPatch
    {
        private const string Tag = "[ABYSSAL-RESET]";

        [HarmonyPrefix]
        private static void Prefix(GM_ArmsRace __instance, out bool __state)
        {
            __state = false;
            try { __state = __instance != null && !__instance.isTransitioning; } catch { }
        }

        [HarmonyPostfix]
        [HarmonyPriority(Priority.Last)]
        private static void Postfix(GM_ArmsRace __instance, bool __state)
        {
            try
            {
                if (!__state || __instance == null || !__instance.isTransitioning) return;
                var comps = UnityEngine.Object.FindObjectsOfType<AbyssalCountdown>();
                if (comps == null) return;
                int reset = 0;
                for (int i = 0; i < comps.Length; i++)
                {
                    var ac = comps[i];
                    if (ac == null || ac.data == null) continue;   // Start has not run: nothing to reset
                    if (!ac.isAbyssalForm && ac.remainingDuration <= 0f && ac.counter <= 0f) continue;
                    try { ac.ResetStuff(); reset++; }
                    catch (Exception ex) { Plugin.Log?.LogWarning(Tag + " reset: " + ex.Message); }
                }
                if (reset > 0)
                    Plugin.Log?.LogInfo(Tag + " reset " + reset.ToString(CultureInfo.InvariantCulture) +
                        " Abyssal Countdown(s) at the point/round end instead of at the post-pick revive (bug 466)");
            }
            catch (Exception ex) { Plugin.Log?.LogWarning(Tag + " " + ex.Message); }
        }
    }
}
