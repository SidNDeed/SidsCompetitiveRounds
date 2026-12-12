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
    /// (the same scene handle) is skipped. The skipped copy stays subscribed,
    /// so the second scene is wrapped by it in vanilla's own order: it becomes
    /// current, and the first is exited and unloaded. A later load of a map
    /// with the same name is a new scene handle and runs as normal.
    ///
    /// WHERE IT ACTS. In every room. It repairs a seat that would otherwise
    /// wait without end, and the master still chooses every map and every
    /// call-in, so it changes no game decision. A crash-type fault is fixed in
    /// every room, also where not everyone runs the mod (Sid's ruling).
    /// Spectators are left alone: the prefix returns at once for them, and
    /// their own RPCA_LoadLevel gate (SpectatorSync.GateMapLoad) admits one
    /// load at a time, drops a repeat of the active scene and queues a
    /// different one. On any exception the handler runs as vanilla's.
    ///
    /// ORDER. This relies on the scenes completing in the order their loads
    /// started, as the engine's load queue runs them. If the second scene
    /// completed first, the seat would end on the first scene and wait, as
    /// the 422 seat did; the game's own handler in that order would enter a
    /// map it has already scheduled to unload. Both are faults; neither is
    /// the order the engine runs.</summary>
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
                if (scene != cur.Scene) return true;
                Plugin.Log?.LogInfo("[MAPLOAD-DUP] skipped a second completion for scene '" + scene.name
                    + "'; the next loaded scene keeps its handler");
                return false;
            }
            catch { return true; }
        }
    }
}
