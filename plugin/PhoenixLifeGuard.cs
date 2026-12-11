using System;
using System.Collections.Generic;
using System.Globalization;
using System.Reflection;
using HarmonyLib;
using Photon.Pun;
using UnityEngine;

namespace CompetitiveRounds
{
    /// <summary>Bug 429: one Phoenix death per death, and one revive per life.
    ///
    /// VANILLA (HealthHandler.cs, decompile). Damage reaches every machine and
    /// each machine runs DoDamage on its own copy of the body; every machine
    /// whose local health crosses zero sends RPCA_Die_Phoenix to All (:286-290).
    /// The handler admits on isPlaying && !dead only (:392) and Phoenix never
    /// sets dead, so one death reaches every machine as up to one copy per
    /// machine, and each copy takes a life (remainingRespawns--) and starts a
    /// charge that revives and blocks. The 429 log shows two revive entries.
    ///
    /// THE FIX (review r1 changed the method; DESIGN-FIX429-R2):
    /// 1. THE DEATH IS ISSUED BY ITS OWNER. Under the gate, a send of
    ///    RPCA_Die_Phoenix from a view this machine does not own is dropped at
    ///    PUN's one send funnel, PhotonNetwork.RPC(view, method, target, player,
    ///    encrypt, params) (PhotonNetwork.cs:2708), which every PhotonView.RPC
    ///    and RpcSecure overload calls (PhotonView.cs:402-420). An RpcTarget.All
    ///    send is executed on the sender inside that funnel (:2762-2765), so a
    ///    dropped send is dropped on the sender as well. Receivers refuse
    ///    NOTHING: every machine executes the same set of death RPCs, so lives
    ///    and charges agree by construction, and every other consumer of the
    ///    call sees only calls that every machine executes.
    ///    Owner authority for the Phoenix branch is the accepted behaviour
    ///    change: where the owner saw a hit blocked and a replica did not, the
    ///    body lives; the replica keeps its local health at or below zero until
    ///    the owner's next Phoenix death or a revive. DoDamage chooses Phoenix
    ///    or final by remainingRespawns (:288), which every machine changes only
    ///    by executing those same calls (:394, :338), so a replica cannot send a
    ///    final death while the body has lives. Final deaths keep vanilla.
    /// 2. ONE REVIVE PER LIFE. Each death vanilla admits gets a serial (counted
    ///    by an observing postfix); its charge revives and blocks only while
    ///    that serial is the latest and the body is still respawning, so a body
    ///    the round's own RevivePlayers restored is not revived again. The
    ///    count is taken in a void PREFIX on vanilla's own admission test
    ///    (isPlaying && !dead, :391): the charge's RespawnPlayer, which reads
    ///    the serial, runs INSIDE the body (DeathEffect.PlayDeath :78), so a
    ///    postfix would count too late. No prefix on the call skips vanilla
    ///    (CombatEvidence, NetworkSeat, TeamHold: all void), so the prefix's
    ///    test admits exactly what the body admits.
    ///
    /// GATE: a whole-room capability quorum over the pre-join cr_phx2 player
    /// property (the cr_wcd1 shape), evaluated live. It decides only whether
    /// THIS machine drops its own non-owner copy; a machine that disagrees for
    /// a moment sends a copy that every machine then admits alike (a vanilla
    /// duplicate, never a split). Empty roster fails closed; offline is true.
    ///
    /// Bug 401 (diagnostic only, every client, ungated): after each completed
    /// Phoenix revive one line with the position and whether it is inside
    /// vanilla's bounds, and at the next death one line with the boundary hits
    /// since. Changes no behaviour.</summary>
    internal static class PhoenixLifeGuard
    {
        internal const string Tag = "[PHOENIX-LIFE]";

        /// <summary>cr_phx2 says "I issue Phoenix deaths only for bodies I own
        /// and complete one revive per life". cr_phx1 (a receiver-side guard)
        /// never shipped; the new key keeps any build with that meaning out.</summary>
        internal const string CapabilityProp = "cr_phx2";
        internal const int CapabilityValue = 1;

        internal const string DiagKey = "phoenix-life-guard";
        internal const string Diag401Key = "phoenix-401-diag";

        /// <summary>Both patches' cleanups set these, only when they attached (#83).</summary>
        internal static bool SendLive, SerialLive;
        internal static bool PatchesLive { get { return SendLive && SerialLive; } }

        private static bool _staged;
        private static bool _stageFailedPermanently;
        private static string _lastLogKey = "";
        private static int _cacheFrame = -1;
        private static bool _cacheVerdict;

        private static readonly Dictionary<int, int> _serial = new Dictionary<int, int>();

        // ── capability, the WeaponCooldownReset rules (#287) ─────────────────

        internal static void StageCapability(string source)
        {
            try
            {
                if (_staged || _stageFailedPermanently) return;
                if (!PatchesLive)
                {
                    _stageFailedPermanently = true;
                    Plugin.Log.LogError(Tag + " the send-funnel or serial patch did NOT attach - "
                        + CapabilityProp + " is not staged and the Phoenix guard is off for this session (vanilla everywhere)");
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
                Plugin.Log.LogError(Tag + " staging failed, the one-life Phoenix guard is "
                    + "disabled for this session: " + ex.Message);
            }
        }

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
                    + " - mod disabled, vanilla Phoenix handling everywhere");
            }
            catch (Exception ex) { Plugin.Log.LogWarning(Tag + " revoke failed: " + ex.Message); }
        }

        /// <summary>REPLICATED inputs only, exactly as
        /// WeaponCooldownReset.AllFightersCapable. Empty fails closed.</summary>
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
                if (actor == null) return false;   // an unreadable entry fails the census closed (472 r1, same class)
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

        /// <summary>Live, once per frame; fail-closed on every arm; logs a
        /// CHANGE in the verdict.</summary>
        internal static bool Active()
        {
            try
            {
                if (Plugin.modDisabled || !PatchesLive) return false;
                if (Time.frameCount == _cacheFrame) return _cacheVerdict;
                string where;
                int fighters = 0, missing = -1;
                bool v;
                bool offline = false;
                try { offline = PhotonNetwork.OfflineMode; } catch { }
                if (offline) { v = true; where = "offline"; fighters = 1; }
                else if (!PhotonNetwork.InRoom) { v = false; where = "no-room"; }
                else { v = AllFightersCapable(out fighters, out missing); where = "online"; }
                _cacheFrame = Time.frameCount;
                _cacheVerdict = v;
                string key = (v ? "owner-issued" : "vanilla") + "|" + where + "|" + fighters + "|" + missing;
                if (key != _lastLogKey)
                {
                    _lastLogKey = key;
                    Plugin.Log.LogInfo(Tag + " whole-room gate: " + (v ? "owner-issued" : "vanilla")
                        + " (" + where + ", fighters=" + fighters.ToString(CultureInfo.InvariantCulture)
                        + (missing >= 0 ? ", first without " + CapabilityProp + "=actor "
                            + missing.ToString(CultureInfo.InvariantCulture) : "") + ")");
                }
                return v;
            }
            catch (Exception ex)
            {
                VanillaFixSupport.LogError("PhoenixLifeGuard", ex);
                return false;
            }
        }

        /// <summary>Every room edge: OnLeftRoom, OnDisconnected, OnJoinedRoom.
        /// Serials, the 401 watches, the verdict log key and both diagnostic
        /// budgets.</summary>
        internal static void ResetForRoomChange()
        {
            _lastLogKey = "";
            _cacheFrame = -1;
            _serial.Clear();
            _oobSinceRevive.Clear();
            VanillaFixSupport.ResetDiag(DiagKey);
            VanillaFixSupport.ResetDiag(Diag401Key);
        }

        // ── 1. the owner issues the death ────────────────────────────────────

        internal const string PhoenixRpc = "RPCA_Die_Phoenix";

        /// <summary>PUN send funnel prefix: true lets the send go.</summary>
        internal static bool AllowSend(PhotonView view, string methodName)
        {
            if (methodName != PhoenixRpc) return true;
            if (view == null || view.IsMine) return true;
            if (!Active()) return true;
            if (VanillaFixSupport.TryReserveDiag(DiagKey, 8))
                VanillaFixSupport.WriteReservedDiag(Tag + " Phoenix death for view "
                    + view.ViewID.ToString(CultureInfo.InvariantCulture)
                    + " not sent from this machine: its owner issues it (bug 429)");
            return false;
        }

        /// <summary>RPCA_Die_Phoenix void prefix, observing only: counts the
        /// call when vanilla's body will admit it (isPlaying && !dead).</summary>
        internal static void NoteAdmitted(HealthHandler hh)
        {
            var data = hh != null ? hh.data : null;
            if (data == null || data.player == null) return;
            if (!data.isPlaying || data.dead) return;
            int pid = data.player.PlayerID;
            int n;
            _serial.TryGetValue(pid, out n);
            _serial[pid] = n + 1;
            NoteDeath(pid, "phoenix");
        }

        internal static int CurrentSerial(int pid)
        {
            int n;
            return _serial.TryGetValue(pid, out n) ? n : 0;
        }

        // ── 2. one revive per life ───────────────────────────────────────────

        /// <summary>SafeRespawn, before Revive and block: true when this
        /// charge's death is still the player's latest admitted one and the
        /// body has not been revived by anything else. Always true outside the
        /// gate (vanilla).</summary>
        internal static bool MayComplete(int pid, int serial, HealthHandler hh)
        {
            try
            {
                if (!Active()) return true;
                string why = null;
                if (serial != CurrentSerial(pid)) why = "a later death was admitted";
                else if (hh != null && !hh.isRespawning) why = "the body was already revived";
                if (why == null) return true;
                if (VanillaFixSupport.TryReserveDiag(DiagKey, 8))
                    VanillaFixSupport.WriteReservedDiag(Tag + " Phoenix revive for PlayerID="
                        + pid.ToString(CultureInfo.InvariantCulture)
                        + " not repeated (" + why + "): one revive per life (bug 429)");
                return false;
            }
            catch { return true; }
        }

        // ── bug 401 diagnostic (ungated, no behaviour) ───────────────────────

        private static readonly Dictionary<int, int> _oobSinceRevive = new Dictionary<int, int>();

        internal static void NoteRevived(Player target)
        {
            try
            {
                if (target == null || target.data == null) return;
                int pid = target.PlayerID;
                _oobSinceRevive[pid] = 0;
                if (!VanillaFixSupport.TryReserveDiag(Diag401Key, 12)) return;
                Vector3 p = target.data.transform.position;
                bool inBounds = p.x > -35.56f && p.x < 35.56f && p.y > -20f && p.y < 20f;
                VanillaFixSupport.WriteReservedDiag(
                    "[PHOENIX-DIAG] revived PlayerID=" + pid.ToString(CultureInfo.InvariantCulture)
                    + " at (" + p.x.ToString("0.00", CultureInfo.InvariantCulture) + ", "
                    + p.y.ToString("0.00", CultureInfo.InvariantCulture) + ") "
                    + (inBounds ? "inside" : "OUTSIDE") + " vanilla bounds");
            }
            catch { }
        }

        internal static void NoteBoundaryHit(CharacterData data)
        {
            try
            {
                if (data == null || data.player == null) return;
                int pid = data.player.PlayerID;
                int n;
                if (_oobSinceRevive.TryGetValue(pid, out n)) _oobSinceRevive[pid] = n + 1;
            }
            catch { }
        }

        internal static void NoteDeath(int pid, string kind)
        {
            try
            {
                int n;
                if (!_oobSinceRevive.TryGetValue(pid, out n)) return;
                _oobSinceRevive.Remove(pid);
                if (!VanillaFixSupport.TryReserveDiag(Diag401Key, 12)) return;
                VanillaFixSupport.WriteReservedDiag(
                    "[PHOENIX-DIAG] next death of PlayerID=" + pid.ToString(CultureInfo.InvariantCulture)
                    + " after a Phoenix revive: " + kind + ", boundary hits since the revive="
                    + n.ToString(CultureInfo.InvariantCulture));
            }
            catch { }
        }
    }

    /// <summary>Bug 429: the send side. PUN's one funnel for every RPC send
    /// (PhotonNetwork.RPC(PhotonView, string, RpcTarget, Player, bool,
    /// object[])); a bool prefix that drops only a non-owner's
    /// RPCA_Die_Phoenix under the gate and lets every other call through.</summary>
    [HarmonyPatch]
    internal static class PhoenixOwnerSendPatch
    {
        private static MethodBase TargetMethod()
        {
            var m = AccessTools.Method(typeof(PhotonNetwork), "RPC", new[] {
                typeof(PhotonView), typeof(string), typeof(RpcTarget), typeof(Photon.Realtime.Player),
                typeof(bool), typeof(object[]) });
            if (m == null) throw new Exception("PhotonNetwork.RPC(view, method, target, player, encrypt, params) not found - the Phoenix owner send is off");
            return m;
        }

        [HarmonyPrefix]
        private static bool Prefix(PhotonView __0, string __1)
        {
            try { return PhoenixLifeGuard.AllowSend(__0, __1); }
            catch { return true; }
        }

        [HarmonyCleanup]
        private static Exception Cleanup(MethodBase original, Exception exception)
        {
            if (original != null) return exception;
            if (exception == null) PhoenixLifeGuard.SendLive = true;
            return VanillaFixSupport.Cleanup("PhoenixOwnerSend", exception);
        }
    }

    /// <summary>Bug 429: the serial of each death vanilla admits. Observes
    /// only: a void prefix, it refuses nothing (review r1).</summary>
    [HarmonyPatch(typeof(HealthHandler), "RPCA_Die_Phoenix")]
    internal static class PhoenixLifeSerialPatch
    {
        [HarmonyPrefix]
        private static void Prefix(HealthHandler __instance)
        {
            try { PhoenixLifeGuard.NoteAdmitted(__instance); } catch { }
        }

        [HarmonyCleanup]
        private static Exception Cleanup(MethodBase original, Exception exception)
        {
            if (original != null) return exception;
            if (exception == null) PhoenixLifeGuard.SerialLive = true;
            return VanillaFixSupport.Cleanup("PhoenixLifeSerial", exception);
        }
    }

    /// <summary>Bug 401 diagnostic: a final death ends the watch too.</summary>
    [HarmonyPatch(typeof(HealthHandler), "RPCA_Die")]
    internal static class PhoenixDiagFinalDeathPatch
    {
        [HarmonyPrefix]
        private static void Prefix(HealthHandler __instance)
        {
            try
            {
                var data = __instance != null ? __instance.data : null;
                if (data == null || data.player == null || !data.isPlaying || data.dead) return;
                PhoenixLifeGuard.NoteDeath(data.player.PlayerID, "final");
            }
            catch { }
        }
    }

    /// <summary>Bug 401 diagnostic: vanilla's boundary hit, shown on every
    /// machine through its child RPC.</summary>
    [HarmonyPatch(typeof(OutOfBoundsHandler), "RPCA_DisplayOutOfBounds")]
    internal static class PhoenixDiagBoundaryPatch
    {
        [HarmonyPostfix]
        private static void Postfix(OutOfBoundsHandler __instance)
        {
            try { if (__instance != null) PhoenixLifeGuard.NoteBoundaryHit(__instance.data); } catch { }
        }
    }
}
