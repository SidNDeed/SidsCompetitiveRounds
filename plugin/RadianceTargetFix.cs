using System;
using System.Collections.Generic;
using System.Globalization;
using System.Reflection;
using HarmonyLib;
using Photon.Pun;
using UnityEngine;

namespace CompetitiveRounds
{
    /// <summary>Bug 465: "the waves sometimes do no damage to other players"
    /// (Radiance).
    ///
    /// VANILLA (LineRangeEffect.cs, PlayerManager.cs, decompile). The wave's
    /// owner asks GetClosestPlayerInTeam(centre, other team, needVision) every
    /// frame and spends the wave (done) on the first player inside the ±2 band
    /// of its radius. GetClosestPlayerInTeam's liveness test reads players[i]
    /// where it means playersInTeam[i]: it tests the dead flag of whoever sits
    /// at the same index of the WHOLE roster. In a 1v2 with the roster [solo,
    /// p1, p2], the solo's wave against team [p1, p2] reads solo's and p1's
    /// flags: with p1 dead, live p2 is skipped and the corpse p1 is admitted,
    /// so a corpse can take the wave while a live opponent goes untouched. In
    /// a 1v1 the first player's waves read the owner's own flag, so they stop
    /// working once their owner has died.
    ///
    /// THE FIX (only outside FFA, whose own replacement already tests each
    /// target, and only under the gate): replicate vanilla's Update with the
    /// liveness test on the candidate itself. Line of sight (vanilla's
    /// CanSeePlayer), the band, the single hit per wave, the damage and the
    /// knockback formulas and owner authority are vanilla's, unchanged. Other
    /// callers of GetClosestPlayerInTeam (Chase, LineOfSightTrigger,
    /// RadarShot) are left alone.
    ///
    /// GATE: a whole-room capability quorum over the pre-join cr_rad1 player
    /// property, the cr_wcd1 shape, because it changes who takes damage. The
    /// wave is judged by its owner alone and its hit travels the ordinary
    /// damage RPC, so the owner's own judgement is the only one that acts and
    /// a live quorum (no latch) cannot split a shared simulation. Empty
    /// roster fails closed; offline is true by construction.
    ///
    /// DIAGNOSTIC (every client, ungated, owner side, outside FFA): one line
    /// per wave and opponent when the ring passes over that opponent with no
    /// hit, with the separation before and after, the frame time, whether the
    /// opponent was dead, whether the wave was already spent, and vanilla's
    /// line-of-sight blocker if any. Changes no behaviour.</summary>
    internal static class RadianceTargetFix
    {
        internal const string Tag = "[RADIANCE-TARGET]";

        /// <summary>A key is NEVER reused for changed semantics: cr_rad1 says
        /// "my Radiance waves test each candidate's own dead flag". Any change
        /// to that takes cr_rad2.</summary>
        internal const string CapabilityProp = "cr_rad1";
        internal const int CapabilityValue = 1;

        internal const string DiagKey = "radiance-target";
        internal const string MissKey = "radiance-miss-diag";

        /// <summary>Vanilla's band half-width (LineRangeEffect.Update).</summary>
        internal const float Band = 2f;

        /// <summary>Set by the replacement's cleanup, only when it attached (#83).</summary>
        internal static bool PatchesLive;

        private static bool _staged;
        private static bool _stageFailedPermanently;
        private static string _lastLogKey = "";
        private static int _cacheFrame = -1;
        private static bool _cacheVerdict;

        // ── capability, the WeaponCooldownReset rules (#287) ─────────────────

        internal static void StageCapability(string source)
        {
            try
            {
                if (_staged || _stageFailedPermanently) return;
                if (!PatchesLive)
                {
                    _stageFailedPermanently = true;
                    Plugin.Log.LogError(Tag + " LineRangeEffect.Update patch did NOT attach - "
                        + "the Radiance target fix is disabled for this session (vanilla everywhere)");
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
                Plugin.Log.LogError(Tag + " staging failed, the Radiance target fix is "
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
                    + " - mod disabled, vanilla Radiance targeting everywhere");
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

        /// <summary>Fail-closed on every arm; once per frame; logs a CHANGE in
        /// the verdict.</summary>
        internal static bool ShouldApply()
        {
            try
            {
                if (Plugin.modDisabled || !PatchesLive) return false;
                if (Time.frameCount == _cacheFrame) return _cacheVerdict;
                bool v;
                string where;
                int fighters = 0, missing = -1;
                bool offline = false;
                try { offline = PhotonNetwork.OfflineMode; } catch { }
                if (offline) { v = true; where = "offline"; fighters = 1; }
                else if (!PhotonNetwork.InRoom) { v = false; where = "no-room"; }
                else { v = AllFightersCapable(out fighters, out missing); where = "online"; }
                _cacheFrame = Time.frameCount;
                _cacheVerdict = v;
                string key = (v ? "fix" : "vanilla") + "|" + where + "|" + fighters + "|" + missing;
                if (key != _lastLogKey)
                {
                    _lastLogKey = key;
                    Plugin.Log.LogInfo(Tag + " whole-room gate: " + (v ? "fix" : "vanilla")
                        + " (" + where + ", fighters=" + fighters.ToString(CultureInfo.InvariantCulture)
                        + (missing >= 0 ? ", first without " + CapabilityProp + "=actor "
                            + missing.ToString(CultureInfo.InvariantCulture) : "") + ")");
                }
                return v;
            }
            catch (Exception ex)
            {
                VanillaFixSupport.LogError("RadianceTargetFix", ex);
                return false;
            }
        }

        internal static void ResetForRoomChange()
        {
            _lastLogKey = "";
            _cacheFrame = -1;
        }

        // ── the fix ──────────────────────────────────────────────────────────

        /// <summary>Vanilla's GetClosestPlayerInTeam(centre, other team,
        /// needVision: true), with the liveness test on the candidate itself.</summary>
        internal static Player ClosestLiveVisibleOpponent(LineRangeEffect wave)
        {
            var pm = PlayerManager.instance;
            var owner = wave.owner;
            if (pm == null || owner == null) return null;
            Vector3 centre = wave.transform.position;
            Player[] team = pm.GetPlayersInTeam(pm.GetOtherTeam(owner.TeamID));
            float best = float.MaxValue;
            Player result = null;
            for (int i = 0; i < team.Length; i++)
            {
                var p = team[i];
                if (p == null || p.data == null || p.data.dead) continue;
                float d = Vector2.Distance(centre, p.transform.position);
                if (pm.CanSeePlayer(centre, p).canSee && d < best)
                {
                    best = d;
                    result = p;
                }
            }
            return result;
        }

        // ── bug 465 miss diagnostic (ungated, no behaviour) ──────────────────

        private class WaveWatch
        {
            public readonly Dictionary<int, float> LastSep = new Dictionary<int, float>();
            public readonly HashSet<int> Logged = new HashSet<int>();
            public bool WasDone;
        }

        private static readonly System.Runtime.CompilerServices.ConditionalWeakTable<LineRangeEffect, WaveWatch>
            _watch = new System.Runtime.CompilerServices.ConditionalWeakTable<LineRangeEffect, WaveWatch>();

        /// <summary>LineRangeEffect.Update postfix, owner side, outside FFA.
        /// A crossing is the opponent's signed separation from the ring
        /// (distance minus radius) going from outside to inside between two
        /// frames; with the wave not spent this frame, the ring passed over
        /// that opponent without a hit.</summary>
        internal static void ObserveWave(LineRangeEffect wave)
        {
            var pm = PlayerManager.instance;
            var owner = wave.owner;
            if (pm == null || owner == null || wave.lineEffect == null) return;
            var w = _watch.GetValue(wave, _ => new WaveWatch());
            bool done = wave.done;
            bool spentThisFrame = done && !w.WasDone;
            w.WasDone = done;
            Vector3 centre = wave.transform.position;
            float radius = wave.lineEffect.GetRadius();
            Player[] team = pm.GetPlayersInTeam(pm.GetOtherTeam(owner.TeamID));
            for (int i = 0; i < team.Length; i++)
            {
                var p = team[i];
                if (p == null || p.data == null) continue;
                int pid = p.PlayerID;
                float sep = Vector2.Distance(centre, p.transform.position) - radius;
                float prev;
                bool had = w.LastSep.TryGetValue(pid, out prev);
                w.LastSep[pid] = sep;
                if (!had || !(prev > 0f && sep < 0f)) continue;
                if (spentThisFrame || w.Logged.Contains(pid)) continue;
                w.Logged.Add(pid);
                // Budget first (review r1): a spent budget builds no line and
                // casts no ray.
                if (!VanillaFixSupport.TryReserveDiag(MissKey, 12)) return;
                VanillaFixSupport.WriteReservedDiag(
                    "[RADIANCE-DIAG] wave of PlayerID=" + owner.PlayerID.ToString(CultureInfo.InvariantCulture)
                    + " passed over PlayerID=" + pid.ToString(CultureInfo.InvariantCulture)
                    + " with no hit: separation " + prev.ToString("0.00", CultureInfo.InvariantCulture)
                    + " -> " + sep.ToString("0.00", CultureInfo.InvariantCulture)
                    + " (band +-" + Band.ToString("0", CultureInfo.InvariantCulture) + "), radius "
                    + radius.ToString("0.00", CultureInfo.InvariantCulture)
                    + ", frame " + (Time.deltaTime * 1000f).ToString("0.0", CultureInfo.InvariantCulture) + " ms"
                    + ", target dead=" + (p.data.dead ? "yes" : "no")
                    + ", wave already spent=" + (done ? "yes" : "no")
                    + ", sight " + Blocker(pm, centre, p));
            }
        }

        /// <summary>Vanilla CanSeePlayer's ray, naming the nearest blocking
        /// object's root.</summary>
        private static string Blocker(PlayerManager pm, Vector2 from, Player p)
        {
            try
            {
                Vector2 to = p.data.playerVel.position;
                var hits = Physics2D.RaycastAll(from, (to - from).normalized, Vector2.Distance(from, to), pm.canSeePlayerMask);
                string name = null;
                float best = float.PositiveInfinity;
                for (int i = 0; i < hits.Length; i++)
                {
                    var t = hits[i].transform;
                    if (!t || t.root.GetComponent<SpawnedAttack>() || t.root.GetComponent<Player>()) continue;
                    if (hits[i].distance < best) { best = hits[i].distance; name = t.root.name; }
                }
                return name == null ? "clear" : "blocked by " + name;
            }
            catch { return "unknown"; }
        }
    }

    /// <summary>Bug 465: the gated replacement of LineRangeEffect.Update
    /// outside FFA. FFA returns at once: its own replacement
    /// (LineRangeEffect_FfaOwnerExclusion_Patch) decides there and returns
    /// false, and HarmonyX runs every prefix (#352).
    /// THE CONTRACT (review r1): the setup paths BEFORE the replacement takes
    /// the wave (FFA, a spent or foreign wave, the gate closed, a missing owner
    /// or line, a fault while choosing the target) return true, so vanilla
    /// runs as before. Once it has taken the wave, EVERY exit returns false:
    /// no target, out of the band, a hit, or a fault while hitting. Returning
    /// true there would run vanilla's mis-indexed targeting for that frame,
    /// the very defect this replaces.</summary>
    [HarmonyPatch(typeof(LineRangeEffect), "Update")]
    internal static class RadianceTargetPatch
    {
        [HarmonyPrefix]
        private static bool Prefix(LineRangeEffect __instance)
        {
            Player target;
            float radius;
            try
            {
                if (FfaMode.EngineActive()) return true;
                if (__instance == null || __instance.done || __instance.spawned == null
                    || !__instance.spawned.IsMine()) return true;   // vanilla returns at once too
                if (!RadianceTargetFix.ShouldApply()) return true;
                if (__instance.owner == null || __instance.lineEffect == null) return true;
                target = RadianceTargetFix.ClosestLiveVisibleOpponent(__instance);
                radius = __instance.lineEffect.GetRadius();
            }
            catch (Exception ex)
            {
                VanillaFixSupport.LogError("RadianceTargetFix", ex);
                return true;   // nothing applied yet: vanilla
            }
            if (target == null) return false;
            try
            {
                Vector3 centre = __instance.transform.position;
                float d = Vector2.Distance(centre, target.transform.position);
                if (d < radius + RadianceTargetFix.Band && d > radius - RadianceTargetFix.Band)
                {
                    __instance.done = true;
                    float scale = __instance.transform.localScale.x;
                    Vector3 dir = (target.transform.position - centre).normalized;
                    target.data.healthHandler.CallTakeDamage(__instance.dmg * scale * dir, target.transform.position, null, __instance.owner);
                    target.data.healthHandler.CallTakeForce(__instance.knockback * scale * dir);
                }
            }
            catch (Exception ex) { VanillaFixSupport.LogError("RadianceTargetFix", ex); }
            return false;
        }

        /// <summary>The miss diagnostic, after whichever Update ran.</summary>
        [HarmonyPostfix]
        private static void Postfix(LineRangeEffect __instance)
        {
            try
            {
                if (FfaMode.EngineActive()) return;
                if (__instance == null || __instance.spawned == null || !__instance.spawned.IsMine()) return;
                RadianceTargetFix.ObserveWave(__instance);
            }
            catch { }
        }

        [HarmonyCleanup]
        private static Exception Cleanup(MethodBase original, Exception exception)
        {
            if (original != null) return exception;
            if (exception == null) RadianceTargetFix.PatchesLive = true;
            return VanillaFixSupport.Cleanup("RadianceTargetFix", exception);
        }
    }
}
