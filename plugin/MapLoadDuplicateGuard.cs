using System;
using System.Collections.Generic;
using System.Reflection;
using HarmonyLib;
using UnityEngine.SceneManagement;

namespace CompetitiveRounds
{
    /// <summary>Bug 422: "the map did not load, the opponent floated".
    ///
    /// VANILLA (MapManager.cs, decompile). RPCA_LoadLevel (:186-191) starts an
    /// additive load and subscribes OnLevelFinishedLoading to sceneLoaded once
    /// per call. When two loads start in one frame the handler is subscribed
    /// twice. The first scene's sceneLoaded runs both copies. The first copy
    /// wraps that scene and unsubscribes one copy (:155). The second copy finds
    /// the same scene already current, schedules its unload (:158), exits it
    /// and wraps it again. The second scene's sceneLoaded then has no handler,
    /// so currentLevelID never reaches the id in the master's call-in, and
    /// WaitForMapToBeLoaded (:93-98) waits for good. The seat never moves onto
    /// the master's map. The 422 log shows two LOADING SCENE lines before
    /// either FINISHED, and then no CALL IN.
    ///
    /// THE FIX. A run of the handler for the scene that is already current
    /// (the same valid scene handle) is skipped. Vanilla's first run removes
    /// one of the two registrations (:155); a skipped run removes none, so
    /// one registration is left, and the second scene's sceneLoaded runs it
    /// in vanilla's own order: that scene becomes current, and the first is
    /// exited and unloaded. A later load of a map with the same name is a new
    /// scene handle and runs as normal. An invalid handle is never skipped.
    ///
    /// WHERE IT ACTS. In every room. It repairs a seat that would otherwise
    /// wait without end. The master still chooses every map. On a seat that
    /// is not the master it changes no game decision. On a MASTER that itself
    /// overlaps, it changes the id the master's call-in sends
    /// (GM_ArmsRace.cs:230, :252, :299 read currentLevelID): the live second
    /// scene's id, where the base game would send the first scene's, which it
    /// has scheduled to unload. The 422 path cannot overlap on the master: its
    /// two loads are GameOverRematch's (:342) and DoStartGame's (:214), and
    /// at least one frame (:381) and 0.25 s (:210) separate them there, while
    /// an additive load completes the next frame. Only a receiver, which gets
    /// both loads over the network, can take them in one frame.
    /// THE MIXED CORNER, stated so it can be tested: where both the master and
    /// a fighter overlap and only one of them has this guard, the seat on the
    /// other scene waits without end; without the guard both would stand on a
    /// scene scheduled to unload.
    /// A crash-type fault is fixed in every room, also where not everyone runs
    /// the mod (Sid's ruling).
    /// BETWEEN THE TWO COMPLETIONS one registration stays live, for about one
    /// frame on an overlapped seat. The only other scene the game loads is the
    /// main scene, LoadScene(0, Single) (GameManager.cs:60, the restart). If it
    /// completes in that frame, the handler finds no Map, logs the base game's
    /// error and throws at MapManager.cs:154 before it unsubscribes, exactly as
    /// the base game does when the restart lands while any single load is
    /// pending. No additive scene without a Map root loads during a game.
    /// Spectators are left alone: the prefix returns at once for them, and
    /// their own RPCA_LoadLevel gate (SpectatorSync.GateMapLoad) admits one
    /// load at a time, drops a repeat of the active scene and queues a
    /// different one. On any exception the handler runs as vanilla's.
    ///
    /// ORDER. This relies on the scenes completing in the order their loads
    /// started. The game starts both with LoadScene, and the engine's load
    /// queue is not in the decompile, so that order is assumed here, not
    /// shown. If the second scene completed first, this fix would leave the
    /// seat on the first scene, waiting as the 422 seat did; without the fix,
    /// the game's own handler would in that order enter a map it has already
    /// scheduled to unload. Both are faults.</summary>
    [HarmonyPatch]
    internal static class MapLoadDuplicateGuard_Patch
    {
        private static IEnumerable<MethodBase> TargetMethods()
        {
            var target = AccessTools.Method(typeof(MapManager), "OnLevelFinishedLoading",
                new[] { typeof(Scene), typeof(LoadSceneMode) });
            if (target == null)
                throw new Exception(
                    "MapManager.OnLevelFinishedLoading(Scene, LoadSceneMode) not found - the map load duplicate guard has no target");
            return new MethodBase[] { target };
        }

        [HarmonyPriority(Priority.First)]
        private static bool Prefix(MapManager __instance, Scene scene)
        {
            try
            {
                if (SpectatorPatchSupport.Suppress) return true;
                var cur = __instance.currentMap;
                if (cur == null) return true;
                if (!scene.IsValid()) return true;
                if (scene != cur.Scene) return true;
                Plugin.Log?.LogInfo("[MAPLOAD-DUP] skipped a second completion for scene '" + scene.name
                    + "'; the next loaded scene keeps its handler");
                return false;
            }
            catch { return true; }
        }
    }
}
