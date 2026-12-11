using System;
using System.Collections.Generic;
using System.Globalization;
using System.Reflection;
using HarmonyLib;
using Photon.Pun;
using UnityEngine;

namespace CompetitiveRounds
{
    /// <summary>Bug 429: one Phoenix death admitted, and one revive completed,
    /// per life.
    ///
    /// VANILLA (HealthHandler.cs, decompile). RPCA_Die_Phoenix admits a death
    /// when the body is playing and not dead (:392). Phoenix never sets dead:
    /// it sets isRespawning, deactivates the body and starts the charge, whose
    /// end calls Revive (DeathEffect.RespawnPlayer; ours is
    /// PhoenixRespawnPatch.SafeRespawn). More than one machine can send the
    /// death RPC for one lethal hit, and the RPC handler does not test
    /// isRespawning (only DoDamage does, :269), so a second copy is admitted
    /// too: another life is taken (remainingRespawns-- again) and a second
    /// charge runs, which revives and blocks a second time. The 429 log shows
    /// two revive entries with different sinceAttack values.
    ///
    /// THE FIX, two halves, both only under the gate below:
    /// 1. ADMISSION. A Phoenix death RPC for a body that is still respawning is
    ///    a copy for the life already taken: it is skipped (vanilla's body
    ///    does not run, so no life is taken and no charge starts). So is a
    ///    copy whose PUN send stamp lies within DuplicateWindowMs of the last
    ///    admitted death of that player: a genuine next death can only be sent
    ///    after a revive, and a revive comes a full charge (2.53 s) after the
    ///    previous death reached its sender, so it is stamped at least that
    ///    long after the previous death's own stamp.
    /// 2. COMPLETION. Each admitted death gets a serial; its charge revives and
    ///    blocks only while that serial is still the player's latest AND the
    ///    body is still respawning. A body that something else already revived
    ///    (the round's own RevivePlayers at a point end, in any mode) is not
    ///    revived again; this extends the FFA-only transition fence to every
    ///    mode for the case where it matters, a life that has already been
    ///    restored, and leaves the FFA fence itself untouched.
    ///
    /// GATE: a whole-room capability quorum over the pre-join cr_phx1 player
    /// property, the cr_wcd1 shape, LATCHED when a game starts and at every
    /// accepted point or round end, so one point runs on one decision. It
    /// changes how many lives a duplicate costs and how often a body is
    /// revived, which an unmodded peer would still do the vanilla way, so a
    /// mixed room keeps vanilla. Empty roster fails closed; offline is true by
    /// construction.
    ///
    /// Bug 401 (diagnostic only, every client, ungated): after each completed
    /// Phoenix revive one line with the body's position and whether it lies
    /// inside vanilla's bounds, and at that player's next death one line with
    /// the boundary hits counted since the revive. Changes no behaviour.</summary>
    internal static class PhoenixLifeGuard
    {
        internal const string Tag = "[PHOENIX-LIFE]";

        /// <summary>A key is NEVER reused for changed semantics: cr_phx1 says
        /// "I admit one Phoenix death and complete one revive per life". Any
        /// change to that takes cr_phx2.</summary>
        internal const string CapabilityProp = "cr_phx1";
        internal const int CapabilityValue = 1;

        internal const string DiagKey = "phoenix-life-guard";
        internal const string Diag401Key = "phoenix-401-diag";

        /// <summary>Below the 2.53 s charge, with room for clock estimates.</summary>
        internal const int DuplicateWindowMs = 2000;

        /// <summary>Set by the admission patch's cleanup, only when it attached (#83).</summary>
        internal static bool PatchesLive;

        private static bool _staged;
        private static bool _stageFailedPermanently;
        private static bool _latched;
        private static bool _latchedOnce;
        private static string _lastLogKey = "";

        private static readonly Dictionary<int, int> _serial = new Dictionary<int, int>();
        private static readonly Dictionary<int, int> _lastStamp = new Dictionary<int, int>();

        // ── capability, the WeaponCooldownReset rules (#287) ─────────────────

        internal static void StageCapability(string source)
        {
            try
            {
                if (_staged || _stageFailedPermanently) return;
                if (!PatchesLive)
                {
                    _stageFailedPermanently = true;
                    Plugin.Log.LogError(Tag + " RPCA_Die_Phoenix patch did NOT attach - "
                        + "the one-life Phoenix guard is disabled for this session (vanilla everywhere)");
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

        private static bool Judge(out string where, out int fighters, out int missing)
        {
            where = "online"; fighters = 0; missing = -1;
            if (Plugin.modDisabled || !PatchesLive) { where = "off"; return false; }
            bool offline = false;
            try { offline = PhotonNetwork.OfflineMode; } catch { }
            if (offline) { where = "offline"; fighters = 1; return true; }
            if (!PhotonNetwork.InRoom) { where = "no-room"; return false; }
            return AllFightersCapable(out fighters, out missing);
        }

        /// <summary>Game start and every accepted point/round end.</summary>
        internal static void Latch(string why)
        {
            try
            {
                string where; int fighters, missing;
                bool all = Judge(out where, out fighters, out missing);
                _latched = all;
                _latchedOnce = true;
                string key = (all ? "guard" : "vanilla") + "|" + where + "|" + fighters + "|" + missing;
                if (key == _lastLogKey) return;
                _lastLogKey = key;
                Plugin.Log.LogInfo(Tag + " whole-room gate at " + why + ": " + (all ? "guard" : "vanilla")
                    + " (" + where + ", fighters=" + fighters.ToString(CultureInfo.InvariantCulture)
                    + (missing >= 0 ? ", first without " + CapabilityProp + "=actor "
                        + missing.ToString(CultureInfo.InvariantCulture) : "") + ")");
            }
            catch (Exception ex) { _latched = false; VanillaFixSupport.LogError("PhoenixLifeGuard", ex); }
        }

        /// <summary>The latched decision; before the first latch of a room
        /// (the start patch did not attach), the live judgement, which counts
        /// every fighter present and so never opens with an unmodded peer.</summary>
        internal static bool Active()
        {
            try
            {
                if (Plugin.modDisabled || !PatchesLive) return false;
                if (_latchedOnce) return _latched;
                string where; int fighters, missing;
                return Judge(out where, out fighters, out missing);
            }
            catch { return false; }
        }

        internal static void ResetForRoomChange()
        {
            _latched = false;
            _latchedOnce = false;
            _lastLogKey = "";
            _serial.Clear();
            _lastStamp.Clear();
            _oobSinceRevive.Clear();
        }

        // ── 1. admission ─────────────────────────────────────────────────────

        /// <summary>RPCA_Die_Phoenix prefix. False skips vanilla's body for a
        /// copy of a death already admitted for this life.</summary>
        internal static bool Admit(HealthHandler hh)
        {
            var data = hh != null ? hh.data : null;
            if (data == null || data.player == null) return true;
            if (!data.isPlaying || data.dead) return true;   // vanilla ignores it itself
            int pid = data.player.PlayerID;

            int ts = 0;
            bool hasTs = false;
            try
            {
                if (PoisonSync.RpcStampLive && data.view != null)
                    hasTs = PoisonRpcStampPatch.TryFor(data.view.ViewID, out ts);
            }
            catch { hasTs = false; }

            if (Active())
            {
                string why = null;
                if (hh.isRespawning) why = "body still respawning";
                else if (hasTs)
                {
                    int last;
                    if (_lastStamp.TryGetValue(pid, out last))
                    {
                        int since = unchecked(ts - last);
                        if (since >= 0 && since < DuplicateWindowMs)
                            why = "sent " + since.ToString(CultureInfo.InvariantCulture) + " ms after the admitted death";
                    }
                }
                if (why != null)
                {
                    VanillaFixSupport.DiagLimited(DiagKey,
                        Tag + " duplicate Phoenix death for PlayerID=" + pid.ToString(CultureInfo.InvariantCulture)
                        + " skipped (" + why + "): no second life taken, no second charge (bug 429)", 8);
                    return false;
                }
            }

            int n;
            _serial.TryGetValue(pid, out n);
            _serial[pid] = n + 1;
            if (hasTs) _lastStamp[pid] = ts;
            else _lastStamp.Remove(pid);
            NoteDeath(pid, "phoenix");
            return true;
        }

        internal static int CurrentSerial(int pid)
        {
            int n;
            return _serial.TryGetValue(pid, out n) ? n : 0;
        }

        // ── 2. completion ────────────────────────────────────────────────────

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
                VanillaFixSupport.DiagLimited(DiagKey,
                    Tag + " Phoenix revive for PlayerID=" + pid.ToString(CultureInfo.InvariantCulture)
                    + " not repeated (" + why + "): one revive per life (bug 429)", 8);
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
                Vector3 p = target.data.transform.position;
                bool inBounds = p.x > -35.56f && p.x < 35.56f && p.y > -20f && p.y < 20f;
                _oobSinceRevive[pid] = 0;
                VanillaFixSupport.DiagLimited(Diag401Key,
                    "[PHOENIX-DIAG] revived PlayerID=" + pid.ToString(CultureInfo.InvariantCulture)
                    + " at (" + p.x.ToString("0.00", CultureInfo.InvariantCulture) + ", "
                    + p.y.ToString("0.00", CultureInfo.InvariantCulture) + ") "
                    + (inBounds ? "inside" : "OUTSIDE") + " vanilla bounds", 12);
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
                VanillaFixSupport.DiagLimited(Diag401Key,
                    "[PHOENIX-DIAG] next death of PlayerID=" + pid.ToString(CultureInfo.InvariantCulture)
                    + " after a Phoenix revive: " + kind + ", boundary hits since the revive="
                    + n.ToString(CultureInfo.InvariantCulture), 12);
            }
            catch { }
        }
    }

    /// <summary>Bug 429 admission. Priority.First so the skip decision is
    /// made before the other prefixes observe the RPC (they mirror vanilla's
    /// guard and stay harmless on a skipped copy, which HarmonyX still shows
    /// them, #352).</summary>
    [HarmonyPatch(typeof(HealthHandler), "RPCA_Die_Phoenix")]
    internal static class PhoenixLifeAdmitPatch
    {
        [HarmonyPrefix]
        [HarmonyPriority(Priority.First)]
        private static bool Prefix(HealthHandler __instance)
        {
            try { return PhoenixLifeGuard.Admit(__instance); }
            catch (Exception ex) { VanillaFixSupport.LogError("PhoenixLifeGuard", ex); return true; }
        }

        [HarmonyCleanup]
        private static Exception Cleanup(MethodBase original, Exception exception)
        {
            if (original != null) return exception;
            if (exception == null) PhoenixLifeGuard.PatchesLive = true;
            return VanillaFixSupport.Cleanup("PhoenixLifeGuard", exception);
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

    /// <summary>The gate is latched when a game starts...</summary>
    [HarmonyPatch(typeof(GM_ArmsRace), "DoStartGame")]
    internal static class PhoenixLifeStartPatch
    {
        [HarmonyPrefix]
        private static void Prefix()
        {
            try { PhoenixLifeGuard.Latch("game-start"); } catch { }
        }
    }

    /// <summary>...and at every accepted point or round end (isTransitioning
    /// false to true; FFA's replacement leaves it untouched, so FFA keeps its
    /// game-start decision).</summary>
    [HarmonyPatch(typeof(GM_ArmsRace), "RPCA_NextRound")]
    internal static class PhoenixLifeBoundaryPatch
    {
        [HarmonyPrefix]
        private static void Prefix(GM_ArmsRace __instance, out bool __state)
        {
            __state = __instance != null && !__instance.isTransitioning;
        }

        [HarmonyPostfix]
        private static void Postfix(GM_ArmsRace __instance, bool __state)
        {
            try
            {
                if (__state && __instance != null && __instance.isTransitioning)
                    PhoenixLifeGuard.Latch("point-boundary");
            }
            catch { }
        }
    }
}
