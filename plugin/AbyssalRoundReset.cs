using System;
using System.Globalization;
using System.Linq;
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
            _pendingKey = null;
        }

        // ── One verdict per transition (review round 1, MEDIUM) ────────────
        //
        // Each machine used to judge the quorum itself at its own RPCA_NextRound,
        // so a join or leave still in flight could make the master reset while
        // a peer refused, or the reverse. Now the MASTER alone judges, at its
        // accepted RPCA_NextRound, and publishes the verdict as a room property
        // keyed by that transition: "<master actor>|<key>|<1 or 0>", the key
        // being RPCA_NextRound's six arguments, which every machine receives
        // identically and which change at every transition of a game. Every
        // modded machine applies the reset when the verdict for ITS pending
        // transition says yes, whenever it arrives, until the call-in of the
        // next map (the end of the pick): the master at once, the others on
        // the property's arrival (or at their RPCA_NextRound when it came
        // first). A verdict from anyone but the current master, for another
        // transition, or arriving after the call-in is ignored, and a lost one
        // is never applied: every such case leaves vanilla's own reset at the
        // post-pick revive, which is today's behaviour.
        internal const string VerdictProp = "cr_aby1v";
        private static string _pendingKey;

        internal static string TransitionKey(int losing, int winning, int p1Points, int p2Points, int p1Rounds, int p2Rounds)
        {
            return string.Join(":", new[] { losing, winning, p1Points, p2Points, p1Rounds, p2Rounds }
                .Select(i => i.ToString(CultureInfo.InvariantCulture)).ToArray());
        }

        /// <summary>RPCA_NextRound accepted on this machine (false to true on
        /// isTransitioning). Offline the machine is the whole room and decides
        /// for itself; online only the master decides.</summary>
        internal static void OnTransition(string key)
        {
            _pendingKey = key;
            bool offline = false;
            try { offline = PhotonNetwork.OfflineMode; } catch { }
            if (offline)
            {
                if (ShouldApply()) Apply("offline");
                return;
            }
            if (!PhotonNetwork.InRoom || PhotonNetwork.CurrentRoom == null) { _pendingKey = null; return; }
            if (PhotonNetwork.IsMasterClient)
            {
                bool yes = ShouldApply();
                try
                {
                    PhotonNetwork.CurrentRoom.SetCustomProperties(new ExitGames.Client.Photon.Hashtable
                    {
                        { VerdictProp, PhotonNetwork.LocalPlayer.ActorNumber.ToString(CultureInfo.InvariantCulture)
                            + "|" + key + "|" + (yes ? "1" : "0") }
                    });
                }
                catch (Exception ex) { VanillaFixSupport.LogError("AbyssalRoundReset", ex); }
                if (yes) Apply("master verdict");
                else _pendingKey = null;
                return;
            }
            TryApplyFromRoom("own transition");
        }

        /// <summary>Plugin.OnRoomPropertiesUpdate.</summary>
        internal static void OnRoomProps(ExitGames.Client.Photon.Hashtable changed)
        {
            try
            {
                if (changed == null || !changed.ContainsKey(VerdictProp)) return;
                TryApplyFromRoom("verdict arrived");
            }
            catch (Exception ex) { VanillaFixSupport.LogError("AbyssalRoundReset", ex); }
        }

        /// <summary>The call-in of the next map ends the pick: a verdict after
        /// it is too late to be an early reset.</summary>
        internal static void EndPending()
        {
            _pendingKey = null;
        }

        private static void TryApplyFromRoom(string why)
        {
            try
            {
                if (_pendingKey == null) return;
                if (Plugin.modDisabled || !PatchesLive || !_staged) { _pendingKey = null; return; }
                var room = PhotonNetwork.CurrentRoom;
                var master = PhotonNetwork.MasterClient;
                if (room == null || master == null || room.CustomProperties == null) return;
                object raw;
                if (!room.CustomProperties.TryGetValue(VerdictProp, out raw)) return;
                var s = raw as string;
                if (s == null) return;
                var parts = s.Split('|');
                if (parts.Length != 3) return;
                if (parts[0] != master.ActorNumber.ToString(CultureInfo.InvariantCulture)) return;
                if (parts[1] != _pendingKey) return;   // another transition's verdict: wait for ours
                if (parts[2] == "1") Apply(why);
                else _pendingKey = null;
            }
            catch (Exception ex) { VanillaFixSupport.LogError("AbyssalRoundReset", ex); }
        }

        private static void Apply(string why)
        {
            _pendingKey = null;   // once per transition
            int reset = ResetAll();
            if (reset > 0)
                VanillaFixSupport.DiagLimited(DiagKey,
                    "AbyssalRoundReset: reset " + reset.ToString(CultureInfo.InvariantCulture) +
                    " Abyssal Countdown(s) at the point/round end instead of at the post-pick revive (bug 466, " + why + ")", 6);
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
        private static void Postfix(GM_ArmsRace __instance, bool __state, int losingTeamID, int winningTeamID,
                                    int p1PointsSet, int p2PointsSet, int p1RoundsSet, int p2RoundsSet)
        {
            try
            {
                if (!__state || __instance == null || !__instance.isTransitioning) return;
                AbyssalRoundReset.OnTransition(AbyssalRoundReset.TransitionKey(
                    losingTeamID, winningTeamID, p1PointsSet, p2PointsSet, p1RoundsSet, p2RoundsSet));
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

    /// <summary>The call-in of the next map ends the pick, and with it the
    /// window in which a late verdict may still reset (bug 466). If this does
    /// not attach, the window runs to the next transition, where the pending
    /// key is replaced: a stale verdict never matches a new key.</summary>
    [HarmonyPatch(typeof(MapManager), "RPCA_CallInNewMapAndMovePlayers")]
    internal static class AbyssalRoundResetCallInPatch
    {
        [HarmonyPostfix]
        private static void Postfix()
        {
            try { AbyssalRoundReset.EndPending(); } catch { }
        }
    }
}
