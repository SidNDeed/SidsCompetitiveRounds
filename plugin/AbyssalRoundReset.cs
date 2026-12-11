using System;
using System.Globalization;
using System.Reflection;
using HarmonyLib;
using Photon.Pun;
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
    /// It runs on every replica, as the revive's reset does. The revive still
    /// runs the same reset after the pick; on a body already out of the form
    /// that only zeroes its counters.
    ///
    /// GATE: a whole-room capability quorum over the pre-join <c>cr_aby1</c>
    /// player property, the shape <c>cr_wcd1</c> (WeaponCooldownReset) uses
    /// and the house rule for non-visual vanilla changes requires. Ending the
    /// form early stops its block triggers (the Teleport card's teleports among
    /// them), which moves the holder's body, so it is not a visual-only change.
    /// NOT a room-name prefix (#286) and NOT mod_version (#301). Empty roster
    /// fails CLOSED; offline is true by construction. In a MIXED room nobody
    /// gets the early reset: that is the gate working as designed.</summary>
    internal static class AbyssalRoundReset
    {
        internal const string Tag = "[ABYSSAL-RESET]";

        /// <summary>Capability prop. A key is NEVER reused for changed
        /// semantics (the PoisonSync rule): a client advertising cr_aby1 is
        /// saying "I run Abyssal Countdown's own reset at the accepted point or
        /// round end". Any change to what is reset takes cr_aby2.</summary>
        internal const string CapabilityProp = "cr_aby1";
        internal const int CapabilityValue = 1;

        internal const string DiagKey = "abyssal-round-reset";

        /// <summary>Set by the patch's Harmony cleanup, and only when it
        /// actually attached (#83).</summary>
        internal static bool PatchesLive;

        private static bool _staged;
        private static bool _stageFailedPermanently;
        private static string _lastLogKey = "";

        /// <summary>The same state rules as WeaponCooldownReset.StageCapability
        /// (#287): refuse in a room, merge only from an idle client state,
        /// one-shot, retried from the persistent tick, and only AFTER the
        /// compat verdict.</summary>
        internal static void StageCapability(string source)
        {
            try
            {
                if (_staged || _stageFailedPermanently) return;
                if (!PatchesLive)
                {
                    _stageFailedPermanently = true;
                    Plugin.Log.LogError(Tag + " RPCA_NextRound patch did NOT attach - "
                        + "the round-end Abyssal reset is disabled for this session (vanilla everywhere)");
                    return;
                }
                if (!Plugin.compatCheckComplete) return;
                if (Plugin.modDisabled) { _stageFailedPermanently = true; return; }

                if (PhotonNetwork.InRoom)
                {
                    Plugin.Log.LogError(Tag + " refusing to stage while in a room ("
                        + source + ") - an in-room write is the racy path this protocol forbids");
                    return;
                }

                var st = PhotonNetwork.NetworkClientState;
                if (st != Photon.Realtime.ClientState.Disconnected
                    && st != Photon.Realtime.ClientState.PeerCreated
                    && st != Photon.Realtime.ClientState.ConnectedToMasterServer
                    && st != Photon.Realtime.ClientState.JoinedLobby)
                    return;   // connecting/joining: a merge here can be silently undelivered

                var local = PhotonNetwork.LocalPlayer;
                if (local == null) return;
                local.SetCustomProperties(new ExitGames.Client.Photon.Hashtable
                {
                    { CapabilityProp, CapabilityValue }
                });
                _staged = true;
                Plugin.Log.LogInfo(Tag + " staged " + CapabilityProp + "=" + CapabilityValue
                    + " pre-join (" + source + ", state=" + st + ")");
            }
            catch (Exception ex)
            {
                _stageFailedPermanently = true;
                Plugin.Log.LogError(Tag + " staging failed, the round-end Abyssal reset is "
                    + "disabled for this session: " + ex.Message);
            }
        }

        /// <summary>Withdraw on compat-disable: peers must not count us capable
        /// when the patch will not run.</summary>
        internal static void RevokeCapability()
        {
            try
            {
                if (!_staged) return;
                _staged = false;
                _stageFailedPermanently = true;   // never re-stage this session
                var local = PhotonNetwork.LocalPlayer;
                if (local == null) return;
                local.SetCustomProperties(new ExitGames.Client.Photon.Hashtable
                {
                    { CapabilityProp, 0 }
                });
                Plugin.Log.LogWarning(Tag + " revoked " + CapabilityProp
                    + " - mod disabled, vanilla Abyssal reset everywhere");
            }
            catch (Exception ex) { Plugin.Log.LogWarning(Tag + " revoke failed: " + ex.Message); }
        }

        /// <summary>Quorum from REPLICATED inputs only, exactly as
        /// WeaponCooldownReset.AllFightersCapable: the raw PlayerList filtered
        /// by the replicated spectator prop, every seat counting the same
        /// actors from the same data. Empty fails closed.</summary>
        private static bool AllFightersCapable(out int fighterCount, out int missingActor)
        {
            fighterCount = 0;
            missingActor = -1;
            var list = PhotonNetwork.PlayerList;
            if (list == null || list.Length == 0) return false;
            bool all = true;
            for (int i = 0; i < list.Length; i++)
            {
                var actor = list[i];
                if (actor == null) continue;
                if (RoomActors.IsSpectatorReplicated(actor)) continue;
                fighterCount++;
                object v = null;
                var props = actor.CustomProperties;
                if (props != null) props.TryGetValue(CapabilityProp, out v);
                if (!(v is int) || (int)v != CapabilityValue)
                {
                    all = false;
                    if (missingActor < 0) missingActor = actor.ActorNumber;
                }
            }
            if (fighterCount == 0) return false;
            return all;
        }

        /// <summary>Evaluated once per accepted point/round end. Fail-closed on
        /// every arm; logs a CHANGE in the verdict, not every round.</summary>
        internal static bool ShouldApply()
        {
            try
            {
                if (Plugin.modDisabled || !PatchesLive) return false;

                bool offline = false;
                try { offline = PhotonNetwork.OfflineMode; } catch { }
                if (offline)
                {
                    NoteVerdict("apply", "offline", 1, -1);
                    return true;   // the whole room is this client, by construction
                }
                if (!PhotonNetwork.InRoom) return false;

                int fighters, missing;
                bool all = AllFightersCapable(out fighters, out missing);
                NoteVerdict(all ? "apply" : "vanilla", "online", fighters, missing);
                return all;
            }
            catch (Exception ex)
            {
                VanillaFixSupport.LogError("AbyssalRoundReset", ex);
                return false;
            }
        }

        private static void NoteVerdict(string verdict, string where, int fighters, int missingActor)
        {
            try
            {
                string key = verdict + "|" + where + "|" + fighters + "|" + missingActor;
                if (key == _lastLogKey) return;
                _lastLogKey = key;
                Plugin.Log.LogInfo(Tag + " " + verdict + " (" + where + ", fighters=" + fighters
                    + (missingActor >= 0 ? ", first actor without " + CapabilityProp + "=" + missingActor : "")
                    + ")");
            }
            catch { }
        }

        internal static void ResetForRoomChange()
        {
            _lastLogKey = "";
        }

        /// <summary>Runs the card's own reset on every live AbyssalCountdown
        /// that holds any state. Returns how many were reset.</summary>
        internal static int ResetAll()
        {
            var comps = UnityEngine.Object.FindObjectsOfType<AbyssalCountdown>();
            if (comps == null) return 0;
            int reset = 0;
            for (int i = 0; i < comps.Length; i++)
            {
                var ac = comps[i];
                if (ac == null || ac.data == null) continue;   // Start has not run: nothing to reset
                if (!ac.isAbyssalForm && ac.remainingDuration <= 0f && ac.counter <= 0f) continue;
                try { ac.ResetStuff(); reset++; }
                catch (Exception ex) { VanillaFixSupport.LogError("AbyssalRoundReset", ex); }
            }
            return reset;
        }
    }

    [HarmonyPatch(typeof(GM_ArmsRace), "RPCA_NextRound")]
    internal static class AbyssalRoundResetPatch
    {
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
                if (!AbyssalRoundReset.ShouldApply()) return;
                int reset = AbyssalRoundReset.ResetAll();
                if (reset > 0)
                    VanillaFixSupport.DiagLimited(AbyssalRoundReset.DiagKey,
                        "AbyssalRoundReset: reset " + reset.ToString(CultureInfo.InvariantCulture) +
                        " Abyssal Countdown(s) at the point/round end instead of at the post-pick revive (bug 466)", 6);
            }
            catch (Exception ex) { VanillaFixSupport.LogError("AbyssalRoundReset", ex); }
        }

        [HarmonyCleanup]
        private static Exception Cleanup(MethodBase original, Exception exception)
        {
            if (original != null) return exception;
            if (exception == null) AbyssalRoundReset.PatchesLive = true;
            return VanillaFixSupport.Cleanup("AbyssalRoundReset", exception);
        }
    }
}
