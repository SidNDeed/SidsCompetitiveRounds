using System;
using System.Collections;
using System.Globalization;
using HarmonyLib;
using Photon.Pun;
using UnityEngine;

namespace CompetitiveRounds
{
    /// <summary>Bug 475: the master called in the next map while this seat was
    /// still in (or about to enter) its card pick, so the player picked during
    /// the next point's combat.
    ///
    /// ORDERING IN A HEALTHY ROOM (GM_ArmsRace.RoundTransition / DoStartGame,
    /// decompile). Every seat runs the same pick loop. The master calls
    /// <c>CallInNewMapAndMovePlayers</c> only after its own loop has ended, and
    /// each DoPick in that loop ends only on the picker's
    /// <c>RPCA_DonePicking</c>. That RPC reached the server before the master
    /// could react to it, so it reaches every other seat before the master's
    /// call-in RPC. In a healthy room no seat is picking, or still has a pick
    /// to start, when the call-in arrives for its transition.
    ///
    /// WHAT 475 SHOWS. The master's view of the room disagreed with this seat's
    /// (every point went to team 0 while team 0's only player was the one
    /// dying), and the master ran an empty pick loop for the losing team. Its
    /// call-in reached this seat before this seat had even started its own
    /// pick: the log has "PICK PHASE", then "CALL IN NEW MAP", then the deal.
    /// The pick then ran during combat, and this seat's RoundTransition ended
    /// late, so it revived players and reopened battle mid-point.
    ///
    /// THE CONTAINMENT. Once the master's call-in for the current transition
    /// has arrived, that transition's pick phase is over on this seat:
    /// <list type="bullet">
    /// <item>a DoPick that has not started yet is skipped (the TeamHold skip
    /// pattern: an empty enumerator plus vanilla DoPick's own UI tail);</item>
    /// <item>a pick that is running is ended locally: this seat's own deal is
    /// stopped, the cards it spawned are removed through the owner's
    /// <c>PhotonNetwork.Destroy</c>, and IsPicking drops so the waiting DoPick
    /// returns. No RPC is sent: no RPCA_DonePicking (the master is not waiting
    /// for one) and no card is awarded. A card the player had already picked
    /// before the call-in was applied on every seat by vanilla and stays.</item>
    /// </list>
    /// The seat's own RoundTransition then finishes right after the master's,
    /// instead of whenever the orphaned pick would have ended.
    ///
    /// SCOPE. Every online room (Sid's ruling of 2026-12-11: a fix for a
    /// game-breaking failure may act in mixed rooms). Not offline (the seat is
    /// its own master), not on a spectator seat (it never picks), not in FFA
    /// (FfaMode replaces DoStartGame and the round flow and calls in maps
    /// itself). The epoch is advanced only when vanilla will act on
    /// RPCA_NextRound (isTransitioning false), and at every DoStartGame (the
    /// opening pick, rematches included).</summary>
    internal static class PickCallInFence
    {
        internal const string Tag = "[PICK-FENCE]";

        private static int _epoch;
        private static int _callInEpoch = -1;

        internal static bool Eligible()
        {
            try
            {
                if (PhotonNetwork.OfflineMode || !PhotonNetwork.InRoom) return false;
                if (SpectatorPatchSupport.Suppress) return false;
                if (FfaMode.EngineActive()) return false;
                return true;
            }
            catch { return false; }
        }

        internal static void NewTransition(string why)
        {
            _epoch++;
        }

        internal static bool CallInSeenThisTransition()
        {
            return _callInEpoch == _epoch;
        }

        internal static void OnCallIn(int mapID)
        {
            if (!Eligible()) return;
            _callInEpoch = _epoch;
            var cc = CardChoice.instance;
            if (cc == null || !cc.IsPicking) return;
            EndRunningPick(cc, mapID);
        }

        private static bool LocalIsPicker(CardChoice cc)
        {
            try
            {
                if (cc.pickrID < 0 || PlayerManager.instance == null) return false;
                var p = PlayerManager.instance.GetPlayerWithID(cc.pickrID);
                return p != null && p.data != null && p.data.view != null && p.data.view.IsMine;
            }
            catch { return false; }
        }

        private static void EndRunningPick(CardChoice cc, int mapID)
        {
            int picker = cc.pickrID;
            bool mine = LocalIsPicker(cc);
            int removed = 0;
            if (mine)
            {
                // This seat owns the deal (Pick()/IDoEndPick start ReplaceCards
                // only on the picker's seat) and every coroutine on CardChoice
                // here belongs to it: ReplaceCards, the #309 stale-list wait
                // that wraps it, and IDoEndPick. Stopping them is what keeps a
                // deal or a late RPCA_DonePicking from landing mid-combat.
                try { cc.StopAllCoroutines(); } catch { }
                try
                {
                    var list = cc.spawnedCards;
                    if (list != null)
                    {
                        for (int i = 0; i < list.Count; i++)
                        {
                            var go = list[i];
                            if (go == null) continue;   // Unity fake-null: already gone
                            var pv = go.GetComponent<PhotonView>();
                            if (pv == null || !pv.IsMine) continue;
                            try { PhotonNetwork.Destroy(go); removed++; } catch { }
                        }
                        list.Clear();
                    }
                }
                catch { }
                try { cc.isPlaying = false; } catch { }
                try { cc.picks = 0; } catch { }
            }
            // Local only, on every seat: the master has moved on, so the waiting
            // DoPick must return (vanilla's tail hides the picker UI).
            try { cc.pickrID = -1; } catch { }
            try { cc.IsPicking = false; } catch { }
            Plugin.Log?.LogWarning(Tag + " the master called in map " + mapID.ToString(CultureInfo.InvariantCulture) +
                " while pick for player " + picker.ToString(CultureInfo.InvariantCulture) +
                " was still running (local picker=" + mine + ") - ended it locally, removed " +
                removed.ToString(CultureInfo.InvariantCulture) + " own card(s), no RPC sent (bug 475)");
        }

        internal static IEnumerator SkippedPick()
        {
            // Vanilla DoPick's own tail (CardChoice.DoPick): the round-end
            // sequence has shown the picker visuals before DoPick is entered.
            try { if (UIHandler.instance != null) UIHandler.instance.StopShowPicker(); } catch { }
            try { if (CardChoiceVisuals.instance != null) CardChoiceVisuals.instance.Hide(); } catch { }
            yield break;
        }
    }

    [HarmonyPatch(typeof(GM_ArmsRace), "RPCA_NextRound")]
    internal static class PickCallInFence_NextRoundPatch
    {
        private static void Prefix(GM_ArmsRace __instance)
        {
            try
            {
                if (__instance != null && !__instance.isTransitioning)
                    PickCallInFence.NewTransition("next-round");
            }
            catch { }
        }
    }

    [HarmonyPatch(typeof(GM_ArmsRace), "DoStartGame")]
    internal static class PickCallInFence_StartGamePatch
    {
        private static void Prefix()
        {
            try { PickCallInFence.NewTransition("start-game"); } catch { }
        }
    }

    [HarmonyPatch(typeof(MapManager), "RPCA_CallInNewMapAndMovePlayers")]
    internal static class PickCallInFence_CallInPatch
    {
        private static void Postfix(int mapID)
        {
            try { PickCallInFence.OnCallIn(mapID); }
            catch (Exception ex) { Plugin.Log?.LogWarning(PickCallInFence.Tag + " call-in: " + ex.Message); }
        }
    }

    /// <summary>High priority so the TeamHold skip (Low, honours
    /// __runOriginal) and the other DoPick prefixes see the skip.</summary>
    [HarmonyPatch(typeof(CardChoice), "DoPick")]
    internal static class PickCallInFence_DoPickPatch
    {
        [HarmonyPrefix]
        [HarmonyPriority(Priority.High)]
        private static bool Prefix(int picketIDToSet, ref IEnumerator __result)
        {
            try
            {
                if (!PickCallInFence.Eligible() || !PickCallInFence.CallInSeenThisTransition()) return true;
                __result = PickCallInFence.SkippedPick();
                Plugin.Log?.LogWarning(PickCallInFence.Tag + " the master already called in the next map; pick for player " +
                    picketIDToSet.ToString(CultureInfo.InvariantCulture) + " skipped on this seat (bug 475)");
                return false;
            }
            catch { return true; }
        }
    }
}
