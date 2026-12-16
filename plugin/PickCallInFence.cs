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
    ///
    /// THE CONTAINMENT. The first call-in after a transition starts closes that
    /// transition's pick phase on this seat. The fence is read where each state
    /// of a pick can still act:
    /// <list type="bullet">
    /// <item>StartPick (where a pick really begins, whenever the DoPick that
    /// calls it is first stepped, including a DoPick another patch held back):
    /// a fenced pick does not start; IsPicking stays false, so vanilla DoPick
    /// returns at once and runs its own UI tail.</item>
    /// <item>ReplaceCards, this seat's deal (it runs only on the picker's own
    /// seat): every deal created in a fenced transition is wrapped and stops
    /// at its next step. That covers a deal under way, a deal held by the
    /// #309 stale-list wait, the next deal that this seat's IDoEndPick starts
    /// after a selection, and the final deal that would send
    /// RPCA_DonePicking.</item>
    /// <item>A pick under way at the call-in: the pick sequence is tracked
    /// from StartPick to RPCA_DonePicking, so a picker who has just selected
    /// (vanilla sets pickrID to -1 at once while IDoEndPick runs on) still
    /// counts. It is ended locally. Before a selection, the cards this seat
    /// spawned are removed through the owner's PhotonNetwork.Destroy and
    /// only those entries leave the list. After a selection, IDoEndPick
    /// cleans the cards up as vanilla does. Coroutines are never stopped
    /// wholesale, so another picker's IDoEndPick cleanup still runs.</item>
    /// </list>
    /// No RPC is sent: no RPCA_DonePicking (the master is not waiting for one)
    /// and no card is given. A card picked before the call-in was applied on
    /// every seat by vanilla and stays. The 1v2 extra-pick grant
    /// (OvtExtraPickPatch.ActivePickerId) is cleared with the sequence, so its
    /// picker-restore repair cannot deal again in combat.
    ///
    /// WHICH CALL-IN COUNTS. Only the first one after this seat started a
    /// transition (an accepted RPCA_NextRound, or DoStartGame). A later or
    /// duplicate call-in is ignored, and so is one with no transition started
    /// here (for example right after a mid-game rejoin). The master sends a
    /// transition's call-in before the next transition's RPCA_NextRound, in
    /// order, so a call-in is not taken for the wrong transition while the
    /// master stays the same. The state is reset at every room exit.
    ///
    /// SCOPE. Every online room (Sid's ruling of 2026-12-11: a fix for a
    /// game-breaking failure may act in mixed rooms). Not offline (the seat is
    /// its own master), not on a spectator seat (it never picks), not in FFA
    /// (FfaMode replaces DoStartGame and the round flow and calls in maps
    /// itself).</summary>
    internal static class PickCallInFence
    {
        internal const string Tag = "[PICK-FENCE]";

        private static int _epoch;
        private static int _callInEpoch = -1;
        private static bool _awaitingCallIn;

        // The pick sequence under way on this seat: StartPick to RPCA_DonePicking.
        private static bool _seqActive;
        private static int _seqPicker = -1;
        private static bool _seqMine;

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

        internal static int Epoch { get { return _epoch; } }

        internal static void NewTransition()
        {
            _epoch++;
            _awaitingCallIn = true;
        }

        internal static void ResetForRoomChange()
        {
            _epoch++;
            _awaitingCallIn = false;
            _callInEpoch = -1;
            _seqActive = false;
            _seqPicker = -1;
            _seqMine = false;
        }

        internal static bool Fenced()
        {
            return Eligible() && _callInEpoch == _epoch;
        }

        /// <summary>True when a deal created in transition <paramref name="createdEpoch"/>
        /// must not take another step.</summary>
        internal static bool BlocksDeal(int createdEpoch)
        {
            try { return createdEpoch == _callInEpoch && createdEpoch == _epoch && Eligible(); }
            catch { return false; }
        }

        internal static void OnStartPick(CardChoice cc, int pickerID)
        {
            _seqActive = true;
            _seqPicker = pickerID;
            _seqMine = IsLocalPlayer(pickerID);
        }

        internal static void OnDonePicking()
        {
            _seqActive = false;
            _seqPicker = -1;
            _seqMine = false;
        }

        internal static void OnCallIn(int mapID)
        {
            if (!Eligible()) return;
            if (!_awaitingCallIn) return;   // late, duplicate, or no transition started here
            _awaitingCallIn = false;
            _callInEpoch = _epoch;
            var cc = CardChoice.instance;
            if (cc == null) return;
            if (!cc.IsPicking && !_seqActive) return;   // the healthy case
            EndRunningPick(cc, mapID);
        }

        internal static void ClearExtraPickGrant()
        {
            try { OvtExtraPickPatch.ActivePickerId = -1; } catch { }
        }

        private static bool IsLocalPlayer(int playerID)
        {
            try
            {
                if (playerID < 0 || PlayerManager.instance == null) return false;
                var p = PlayerManager.instance.GetPlayerWithID(playerID);
                return p != null && p.data != null && p.data.view != null && p.data.view.IsMine;
            }
            catch { return false; }
        }

        private static void EndRunningPick(CardChoice cc, int mapID)
        {
            int picker = _seqActive ? _seqPicker : cc.pickrID;
            bool mine = _seqActive ? _seqMine : IsLocalPlayer(cc.pickrID);
            // Vanilla DoPlayerSelect sets pickrID = -1 right after this seat's
            // selection; IDoEndPick then cleans the offer up and starts the next
            // deal, which BlocksDeal stops.
            bool selected = mine && cc.pickrID == -1;
            int removed = 0;
            if (mine && !selected)
            {
                try
                {
                    var list = cc.spawnedCards;
                    if (list != null)
                    {
                        for (int i = list.Count - 1; i >= 0; i--)
                        {
                            var go = list[i];
                            if (go == null) continue;   // Unity fake-null: not ours to judge
                            var pv = go.GetComponent<PhotonView>();
                            if (pv == null || !pv.IsMine) continue;   // another owner's card: untouched
                            try { PhotonNetwork.Destroy(go); removed++; } catch { }
                            list.RemoveAt(i);
                        }
                    }
                }
                catch { }
            }
            if (mine)
            {
                try { cc.isPlaying = false; } catch { }
                try { cc.picks = 0; } catch { }
            }
            ClearExtraPickGrant();
            try { cc.pickrID = -1; } catch { }
            try { cc.IsPicking = false; } catch { }
            OnDonePicking();
            Plugin.Log?.LogWarning(Tag + " the master called in map " + mapID.ToString(CultureInfo.InvariantCulture) +
                " while the pick for player " + picker.ToString(CultureInfo.InvariantCulture) +
                " was under way (local picker=" + mine + ", selected=" + selected + ") - ended it locally, removed " +
                removed.ToString(CultureInfo.InvariantCulture) + " own card(s), no RPC sent (bug 475)");
        }

        internal static IEnumerator GuardDeal(IEnumerator inner, int createdEpoch)
        {
            while (true)
            {
                if (BlocksDeal(createdEpoch)) yield break;
                // Unguarded on purpose: an exception from here is vanilla's own.
                if (!inner.MoveNext()) yield break;
                yield return inner.Current;
            }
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
                    PickCallInFence.NewTransition();
            }
            catch { }
        }
    }

    [HarmonyPatch(typeof(GM_ArmsRace), "DoStartGame")]
    internal static class PickCallInFence_StartGamePatch
    {
        private static void Prefix()
        {
            try { PickCallInFence.NewTransition(); } catch { }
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

    /// <summary>Priority.Last so the 1v2 extra-pick grant (OvtExtraPickPatch,
    /// a StartPick prefix) has been written before a fenced start clears it.
    /// HarmonyX runs every prefix whatever another returns (#352).</summary>
    [HarmonyPatch(typeof(CardChoice), "StartPick")]
    internal static class PickCallInFence_StartPickPatch
    {
        [HarmonyPrefix]
        [HarmonyPriority(Priority.Last)]
        private static bool Prefix(CardChoice __instance, int pickerIDToSet)
        {
            try
            {
                if (__instance == null) return true;
                if (!PickCallInFence.Fenced())
                {
                    PickCallInFence.OnStartPick(__instance, pickerIDToSet);
                    return true;
                }
                PickCallInFence.ClearExtraPickGrant();
                __instance.pickrID = -1;
                __instance.IsPicking = false;   // vanilla DoPick returns at once and hides the picker UI
                Plugin.Log?.LogWarning(PickCallInFence.Tag + " the master already called in the next map; pick for player " +
                    pickerIDToSet.ToString(CultureInfo.InvariantCulture) + " not started on this seat (bug 475)");
                return false;
            }
            catch { return true; }
        }
    }

    [HarmonyPatch(typeof(CardChoice), "RPCA_DonePicking")]
    internal static class PickCallInFence_DonePickingPatch
    {
        private static void Postfix()
        {
            try { PickCallInFence.OnDonePicking(); } catch { }
        }
    }

    /// <summary>Priority.Last, so this wrapper is the outermost: a fenced deal
    /// stops before it steps the #309 stale-list wait or vanilla's body.</summary>
    [HarmonyPatch(typeof(CardChoice), "ReplaceCards")]
    internal static class PickCallInFence_DealPatch
    {
        [HarmonyPostfix]
        [HarmonyPriority(Priority.Last)]
        private static void Postfix(ref IEnumerator __result)
        {
            try
            {
                if (__result == null || !PickCallInFence.Eligible()) return;
                __result = PickCallInFence.GuardDeal(__result, PickCallInFence.Epoch);
            }
            catch { }
        }
    }
}
