using HarmonyLib;
using Photon.Pun;
using System;
using UnityEngine;

namespace CompetitiveRounds
{
    /// <summary>
    /// Scales fresh FFA maps, their camera target, and their kill boundary by
    /// a master-published player count. Missing or small-lobby counts leave
    /// vanilla behavior untouched.
    /// </summary>
    internal static class FfaMapScale
    {
        public const string PropKey = "cr_ffa_scl";
        // Bug #117 (Sid: "check map size is increasing as it should"). It WAS
        // increasing — by 3% at 5 players, which is imperceptible, and the old
        // 1.30 clamp needed 14 players to reach so it was unreachable dead
        // code at FFA_MAX_PLAYERS = 10. 6%/player above 4: 5p -> 1.06,
        // 10p -> 1.36. Raised only together with the MovePlayers fix below —
        // before that fix, raising the factor multiplied the spawn error.
        public const float PerPlayer = 0.06f;
        public const float MaxFactor = 1.40f;

        /// <summary>Factor applied to the current map (1 when unscaled).</summary>
        public static float CurrentFactor { get; private set; } = 1f;

        // ── Self-publish ticket (bug #269) ───────────────────────────────
        //
        // PUN does NOT apply a room property to the client that SET it. The
        // only optimistic local apply lives in
        // LoadBalancingClient.OpSetPropertiesOfRoom and is gated on
        // `!CurrentRoom.BroadcastPropertiesChangeToAll`; RoomOptions'
        // broadcastPropsChangeToAll defaults to TRUE and neither ROUNDS nor
        // this mod ever overrides it (Plugin.cs's RoomOptions sets only
        // MaxPlayers/IsOpen/IsVisible/CustomRoomProperties). So the SETTER's
        // own CurrentRoom.CustomProperties updates only when the server
        // echoes the change back — a full round trip. Peers are fine: the
        // property op and the RPC are both reliable on channel 0 from one
        // sender, so they observe property-then-load.
        //
        // FfaDoStartGame publishes and calls LoadNextLevel() on the very next
        // line, and PhotonNetwork runs an RpcTarget.All RPC LOCALLY and
        // SYNCHRONOUSLY (ExecuteRpc(..., LocalPlayer)), so the master's own
        // SetStartPos ran before its echo returned. It read -1 and ran the
        // FIRST map of every FFA room UNSCALED while every peer scaled it.
        // Because only the master instantiates PhotonMapObjects — at ITS OWN
        // placeholder world positions — every peer then received the crates
        // and saws at unscaled coordinates inside a scaled map, streamed from
        // an authority whose colliders disagreed with their geometry. That is
        // the "boxes spawn at normal map size locations" + vibration report.
        //
        // The round-transition path publishes a full second before its load
        // and so has NOT been seen to fail — but that is a probabilistic
        // latency mask, not a guarantee (Codex r1 find 3): a queued op or a
        // late dispatch past one second reproduces the identical split. The
        // ticket below covers BOTH publish sites, so neither depends on
        // timing.
        //
        // Shape: a ONE-SHOT ticket, not a persistent cache. A persistent
        // cache would need a globally ordered epoch to survive master
        // handoff, and a per-client sequence is not globally monotonic
        // (Codex r1 find 5). One-shot needs no version at all: it is armed by
        // a publish and consumed by the next map load, which is exactly the
        // pairing that is broken.
        private static bool ticketArmed;
        private static int ticketCount = -1;
        // The Room OBJECT, not just its name: a leave and a fast rejoin can
        // produce a DIFFERENT room that carries the SAME server-issued name,
        // with actor numbering reset so we are actor 1 / master again. Name
        // equality alone would let that rejoin consume the previous room's
        // count. PUN allocates a fresh Room per entry, so reference identity
        // is the exact incarnation test.
        private static Photon.Realtime.Room ticketRoomRef;
        private static string ticketRoomName;
        private static int ticketActor = -1;

        /// <summary>The master's own ticket is armed for the next load (the
        /// load gate's count hold never waits on the master's own count).</summary>
        internal static bool TicketArmedNow => ticketArmed;

        private static void ClearTicket()
        {
            ticketArmed = false;
            ticketCount = -1;
            ticketRoomRef = null;
            ticketRoomName = null;
            ticketActor = -1;
        }

        /// <summary>Per-map degrade path: this map load is not being scaled.
        /// Called only from the SetStartPos postfix, which is also the ONLY
        /// consumer of the ticket — so a ticket still armed here was not
        /// consumed by the load it was armed for and must die with it. That
        /// is the one-shot lifetime, not a room lifetime.</summary>
        public static void Reset()
        {
            try { CurrentFactor = 1f; ClearTicket(); }
            catch (Exception ex) { Plugin.Log.LogWarning($"[FFA-SCALE] Reset: {ex.Message}"); }
        }

        /// <summary>Room teardown. Same effect as Reset today, kept as a
        /// separate name because the CALL SITES differ in meaning (a room
        /// exit, not a map that declined to scale) and because the reliable
        /// Photon OnLeftRoom edge must be able to say so explicitly.</summary>
        public static void OnRoomLeft()
        {
            try { CurrentFactor = 1f; ClearTicket(); }
            catch (Exception ex) { Plugin.Log.LogWarning($"[FFA-SCALE] OnRoomLeft: {ex.Message}"); }
        }

        /// <summary>Master handoff invalidates our authority to speak for the
        /// room (Codex r1 find: a former master must not revive a ticket from
        /// an earlier transition and outvote the new master's published
        /// value). Once the switch is observed, the room property is the only
        /// authority.</summary>
        public static void OnMasterClientSwitched()
        {
            try { if (ticketArmed) ClearTicket(); }
            catch { }
        }

        /// <summary>
        /// Master only: publish the live player count before triggering a map
        /// load so every client derives the same scale factor.
        /// </summary>
        public static void MasterPublishCount(int k)
        {
            try
            {
                // V11 item 13 (sender fence): only a master that MasterMaySend()
                // allows publishes; an unkept or lagged master sends nothing.
                if (!FfaLateEntry.MasterMaySend() || !PhotonNetwork.InRoom ||
                    PhotonNetwork.CurrentRoom == null) return;

                // V11 item 13 surface 6: the kept view, so a quarantined body
                // cannot size the map (every body outside a gated sitting).
                int n = 0;
                var players = RoomActors.KeptPlayers();
                if (players != null)
                {
                    foreach (var p in players)
                        if (p != null && p.gameObject != null) n++;
                }
                // In a gated room the count travels as EVT_SCALE {lobby8, game,
                // k, count}, never as the room property (V11 item 13, N3).
                bool gatedRoom = FfaAssembly.SittingGated();

                if (n == 0)
                    n = RoomActors.ActiveFighterCount();   // census: scale by fighters, not actors
                n = Math.Max(2, n);
                // The count named before the rematch prompt's load stands (FfaNextCount).
                if (gatedRoom && k == 0) n = FfaLateEntry.FirstMapCount(FfaMode.GameNumber, n);

                // Capture BOTH identities BEFORE sending. If we sent first and
                // only then found LocalPlayer null, the property would already
                // be on the wire — peers would load with the new count while
                // this seat cleared its ticket and fell back to the old/absent
                // property, recreating the exact master-vs-peer split this
                // patch exists to close (and logging "Photon refused it", which
                // would be false). Fail BEFORE the send instead.
                var room = PhotonNetwork.CurrentRoom;
                var me = PhotonNetwork.LocalPlayer;
                if (!PhotonNetwork.OfflineMode && me == null)
                {
                    ClearTicket();
                    Plugin.Log.LogWarning(
                        "[FFA-SCALE] no local player — count not published, this map falls back to the room property");
                    return;
                }

                bool sent;
                if (gatedRoom)
                {
                    sent = FfaLateEntry.RaiseScale(k, n);
                    // Spectators keep today's property path (they record no
                    // EVT_SCALE: no grant set to judge a sender by), so the
                    // property is still written for them; no gated fighter
                    // reads it (ReadPublishedCount returns before it).
                    var hs = new ExitGames.Client.Photon.Hashtable();
                    hs[PropKey] = n;
                    room.SetCustomProperties(hs);
                }
                else
                {
                    var h = new ExitGames.Client.Photon.Hashtable();
                    h[PropKey] = n;
                    sent = room.SetCustomProperties(h);
                }

                // Arm ONLY on a confirmed enqueue (Codex r1 find 7). The old
                // code ignored the return entirely. If the send is refused we
                // must NOT install a local value: the master would scale while
                // every peer kept the old one, which is this same bug with the
                // seats swapped. RpcTarget.All still executes the load locally
                // whatever happens here, so a failed publish must degrade to
                // "read the room property like everyone else", never to a
                // stalled or cancelled map load.
                if (PhotonNetwork.OfflineMode)
                {
                    // Offline: Photon merges the property synchronously
                    // (Room.SetCustomProperties' isOffline branch), so the
                    // normal read path already sees it. No ticket needed.
                    ClearTicket();
                }
                else if (sent)
                {
                    // Armed from the CAPTURED identities above, never re-read
                    // here: re-reading would reintroduce the null case the
                    // pre-send guard just eliminated. ticketArmed is set LAST
                    // so a throw mid-assignment cannot leave a half-built
                    // ticket armed.
                    ticketCount = n;
                    ticketRoomRef = room;
                    ticketRoomName = room.Name;
                    ticketActor = me.ActorNumber;
                    ticketArmed = true;
                }
                else
                {
                    ClearTicket();
                    Plugin.Log.LogWarning(
                        "[FFA-SCALE] count publish was refused by Photon — this map falls back to the room property");
                }
            }
            catch (Exception ex)
            {
                ClearTicket();
                Plugin.Log.LogWarning($"[FFA-SCALE] MasterPublishCount: {ex.Message}");
            }
        }

        private static float FactorFor(int playerCount)
        {
            return Mathf.Clamp(1f + PerPlayer * (playerCount - 4), 1f, MaxFactor);
        }

        /// <summary>Called ONLY from the SetStartPos postfix — one call per
        /// map load, which is what makes the one-shot ticket sound.</summary>
        private static int ReadPublishedCount()
        {
            try
            {
                var room = PhotonNetwork.CurrentRoom;

                // Consume our own publish first: on the publishing seat the
                // room property lags a full round trip, so the ticket holds
                // the FRESHER value — and it is exactly the value every peer
                // reads for this same map load. Every identity check below is
                // load-bearing: the room REFERENCE (a same-named rejoin is a
                // different incarnation), the room NAME (cheap corroboration),
                // the actor (never honour a ticket we did not write), and
                // still-being-master (a former master must defer to the new
                // master's published value). Spent either way, so a later
                // unpublished load falls through to the property.
                // V11 item 13: still-being-master is the sender fence,
                // MasterMaySend() (an unkept or lagged master's own ticket does
                // not serve its load).
                bool gatedRoom = FfaAssembly.SittingGated();
                if (ticketArmed)
                {
                    bool valid = room != null
                        && ReferenceEquals(ticketRoomRef, room)
                        && ticketRoomName == room.Name
                        && FfaLateEntry.MasterMaySend()
                        && PhotonNetwork.LocalPlayer != null
                        && PhotonNetwork.LocalPlayer.ActorNumber == ticketActor;
                    // Either way the ticket is spent: a valid one is consumed,
                    // and an invalid one can only get staler, so it must never
                    // survive to be re-tested against a later map.
                    int t = ticketCount;
                    ClearTicket();
                    if (valid)
                    {
                        if (gatedRoom) FfaLateEntry.NoteAppliedScale(t);
                        return t;
                    }
                }

                // V11 item 13 (N3): in a gated room the load never reads the
                // room property; it consumes the EVT_SCALE record for its own
                // (game, k), -1 (unscaled) and LAG_OUT when it holds none.
                if (gatedRoom) return FfaLateEntry.ConsumeLoadCount();

                var props = room?.CustomProperties;
                if (props == null || !props.ContainsKey(PropKey)) return -1;
                if (props[PropKey] is int i) return i;
                if (props[PropKey] is string s && int.TryParse(s, out var parsed))
                    return parsed;
            }
            catch (Exception ex)
            {
                Plugin.Log.LogWarning($"[FFA-SCALE] ReadPublishedCount: {ex.Message}");
            }
            return -1;
        }

        [HarmonyPatch(typeof(MapTransition), "SetStartPos")]
        class MapTransition_SetStartPos_FfaScale_Patch
        {
            static void Postfix(Map map)
            {
                bool mapAlreadyScaled = false;
                try
                {
                    if (map == null) return;
                    if (!FfaMode.EngineActive())
                    {
                        Reset();
                        return;
                    }

                    int n = ReadPublishedCount();
                    if (n <= 0)
                    {
                        // Bug #269 hid inside FOUR bug bundles because this
                        // branch was silent: the master simply had no
                        // [FFA-SCALE] line at all on map 1 and nothing said
                        // why. One line here turns the next occurrence into a
                        // grep instead of an investigation.
                        // Room name via DescribeRoom, never raw: on the
                        // broadcast seat the room name is a credential (§7.1)
                        // and that seat's logs reach bug bundles.
                        Plugin.Log.LogWarning(
                            $"[FFA-SCALE] no player count available — this map stays UNSCALED " +
                            $"({Diag2v2.DescribeRoom()} master={PhotonNetwork.IsMasterClient})");
                        Reset();
                        return;
                    }

                    float f = FactorFor(n);
                    if (f <= 1.001f)
                    {
                        Reset();
                        return;
                    }

                    map.transform.localScale = new Vector3(f, f, 1f);
                    map.size *= f;
                    CurrentFactor = f;
                    // From here on the MAP GEOMETRY IS SCALED, so the outer
                    // catch below must not Reset() the factor back to 1 — a
                    // scaled map with f == 1 consumers is precisely bug #269's
                    // divergence, manufactured locally. Unreachable today (only
                    // a log and an inner-guarded scan follow), one edit away
                    // from firing.
                    mapAlreadyScaled = true;
                    Plugin.Log.LogInfo(
                        $"[FFA-SCALE] map scaled x{f:F2} for {n} players (size {map.size:F1})");
                    // Bug #116: while the map is still parked and untouched, look
                    // for static ground for players 5+. Vanilla ships 4 points and
                    // the FFA padding duplicates them, so without this two players
                    // land on the same coordinate. Must run HERE — once
                    // MapTransition.Move starts, each child re-enables its collider
                    // after its own Random delay, so a physics query is
                    // non-deterministic across clients by construction.
                    try
                    {
                        FfaSpawnPoints.ScanForMap(map, f, map.transform.position,
                                                  Math.Max(0, Diag2v2.PlayersNeeded() - 4));
                    }
                    catch (Exception sx)
                    { Plugin.Log.LogWarning($"[FFA-SPAWN] scan hook: {sx.Message}"); }
                }
                catch (Exception ex)
                {
                    // See mapAlreadyScaled above: only degrade to factor 1
                    // when the geometry is still vanilla.
                    if (!mapAlreadyScaled) Reset();
                    Plugin.Log.LogWarning($"[FFA-SCALE] SetStartPos: {ex.Message}");
                }
            }
        }

        /// <summary>
        /// Bug #116: scale the SPAWN TARGET too, or every player lands off
        /// their marker.
        ///
        /// SpawnPoint.Awake caches `localStartPos = transform.localPosition`
        /// once, at scene load, and PlayerManager.MovePlayers consumes THAT
        /// FIELD - not the live transform. localPosition is scale-independent,
        /// so scaling the map root moves the geometry to f*L while every
        /// player is still teleported to L. Vanilla is correct only because
        /// f == 1: MapTransition parks the root at +90 and Enter shifts each
        /// child by -90, so a child lands at exactly localStartPos.
        ///
        /// The error is (f-1)*|L|, directed toward map centre in both axes, on
        /// every round of every 5+ player FFA. Move ends by re-enabling physics
        /// while the player overlaps geometry; PlayerCollision then depenetrates
        /// and, if the overlapped collider is a movable piece, NetworkPhysicsObject
        /// .OnPlayerCollision applies CallTakeDamage + CallTakeForce - which is
        /// exactly Sid's "spawning in/on moveable objects that immediately
        /// discombobulated and killed the players".
        ///
        /// Fixed at the single consumption site rather than by multiplying
        /// SpawnPoint.localStartPos in the GetSpawnPoints postfix: that would
        /// mutate a live component and compound the factor, because
        /// CallInNewMapAndMovePlayers runs more than once per map instance.
        /// </summary>
        // Vanilla's spawn SFX, reached by reflection: SoundEvent lives in
        // SonigonAudioEngine.Runtime and the csproj deliberately does not
        // reference it (same discipline as the UI: no new assembly references
        // for something a MethodInfo can reach). Purely cosmetic - every
        // failure is swallowed, because a missing spawn blip must never be
        // able to take down the round transition.
        private static System.Reflection.FieldInfo fiSpawnSounds;
        private static System.Reflection.PropertyInfo piSoundInstance;
        private static System.Reflection.MethodInfo miSoundPlay;
        private static bool soundReflectResolved;

        private static void PlaySpawnSound(PlayerManager pm, int index, Transform at)
        {
            try
            {
                if (!soundReflectResolved)
                {
                    soundReflectResolved = true;
                    fiSpawnSounds = typeof(PlayerManager).GetField("soundCharacterSpawn",
                        System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.NonPublic
                        | System.Reflection.BindingFlags.Instance);
                    var tSm = AccessTools.TypeByName("Sonigon.SoundManager");
                    if (tSm != null)
                    {
                        piSoundInstance = tSm.GetProperty("Instance",
                            System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.Static);
                        foreach (var m in tSm.GetMethods(System.Reflection.BindingFlags.Public
                                                         | System.Reflection.BindingFlags.Instance))
                        {
                            if (m.Name != "Play") continue;
                            var ps = m.GetParameters();
                            if (ps.Length == 2 && ps[1].ParameterType == typeof(Transform))
                            { miSoundPlay = m; break; }
                        }
                    }
                }
                if (fiSpawnSounds == null || miSoundPlay == null || piSoundInstance == null) return;
                var arr = fiSpawnSounds.GetValue(pm) as Array;
                if (arr == null || arr.Length == 0) return;
                var inst = piSoundInstance.GetValue(null, null);
                if (inst == null) return;
                miSoundPlay.Invoke(inst, new object[] { arr.GetValue(index % arr.Length), at });
            }
            catch { }
        }

        /// <summary>V11 item 13 surface 4: FfaLateRules.PairIndices over the
        /// list's kept flags (an entry is kept when the kept view holds it), or
        /// null, today's positional loop, when no kept view applies.</summary>
        private static int[] PairIndicesFor(System.Collections.Generic.List<global::Player> list,
                                            System.Collections.Generic.List<global::Player> kept)
        {
            if (list == null || kept == null) return null;
            var flags = new bool[list.Count];
            for (int j = 0; j < list.Count; j++)
                flags[j] = list[j] != null && kept.Contains(list[j]);
            return FfaLateRules.PairIndices(flags);
        }

        [HarmonyPatch(typeof(PlayerManager), "MovePlayers")]
        class PlayerManager_MovePlayers_FfaScale_Patch
        {
            static bool Prefix(PlayerManager __instance, SpawnPoint[] spawnPoints)
            {
                try
                {
                    float f = CurrentFactor;
                    // Bug #140 analysis (HIGH): this used to early-out to vanilla
                    // whenever f == 1, which is EXACTLY the case at 3 and 4
                    // players (FactorFor clamps to 1.0 below 5) — i.e. the whole
                    // lower half of FFA's supported range ran vanilla's
                    // MovePlayers. That loop has no null check and no try/catch,
                    // and StartCoroutine runs the first MoveNext SYNCHRONOUSLY,
                    // so a departed player still sitting in PlayerManager.players
                    // (FFA suppresses vanilla's leave teardown by design, #222)
                    // throws and ABORTS the loop — every player at a higher index
                    // never gets moved at all. That is the "stuck where I was
                    // while the map changed" symptom, reached by a different route
                    // than #45/#85. The live log caught the race one step short of
                    // failing: the purge removed 2 dead entries immediately AFTER
                    // MovePlayers had already run.
                    //
                    // So: in FFA this patch now always takes over the loop for its
                    // null-skip, and the SCALE is applied only when there is one.
                    if (!FfaMode.EngineActive()) return true;   // vanilla
                    // V11 item 13 surface 4 (row 42): the list and each entry's
                    // kept flag are read in ONE statement, so the pairing below
                    // always consumes the kept view of the very list it walks.
                    // In a gated running room the spawn points pair with the
                    // kept bodies only, in list order (FfaLateRules.PairIndices):
                    // a quarantined entry takes no index, no point, no Move
                    // coroutine and no spawn sound. An ungated room runs today's
                    // loop (pairIdx stays null, index i pairs with point i).
                    System.Collections.Generic.List<global::Player> roster;
                    int[] pairIdx = PairIndicesFor(roster = __instance?.players,
                                                   FfaLateEntry.GatedRunning ? FfaLateEntry.KeptPlayers() : null);
                    if (roster == null || spawnPoints == null) return true;
                    if (f < 1f) f = 1f;

                    // Bug #116 second half: the padded array repeats vanilla
                    // points, so any index whose target was already claimed this
                    // pass gets a scanned static-ground position instead. If the
                    // scan came up short (a map with nowhere else to stand) the
                    // duplicate is kept — Sid's "unless there's no other options".
                    // Substituting only on COLLISION means the deterministic
                    // per-half-point shuffle still decides who gets which of the
                    // real spawn points; extras just fill the clashes.
                    var used = new System.Collections.Generic.List<Vector3>();
                    // Extras are only scanned on a SCALED map (the SetStartPos
                    // postfix returns before ScanForMap when f == 1), so the
                    // cached list can still hold positions from an earlier,
                    // larger map. Only consult it while scaling is actually
                    // active; at 3-4 players vanilla's four distinct points
                    // cannot clash anyway.
                    var extras = f > 1.001f ? FfaSpawnPoints.Extras : null;
                    int nextExtra = 0;
                    for (int i = 0; i < roster.Count; i++)
                    {
                        int sp = pairIdx != null ? pairIdx[i] : i;
                        var pl = roster[i];
                        if (sp < 0)
                        {
                            if (pl != null) FfaLateEntry.Refused("pair", pl);
                            continue;
                        }
                        if (sp >= spawnPoints.Length) break;   // indices only grow
                        if (pl == null || spawnPoints[sp] == null) continue;
                        Vector3 target = spawnPoints[sp].localStartPos * f;
                        bool clash = false;
                        for (int u = 0; u < used.Count; u++)
                            if ((used[u] - target).sqrMagnitude < 0.01f) { clash = true; break; }
                        if (clash && extras != null && nextExtra < extras.Count)
                            target = extras[nextExtra++];
                        used.Add(target);
                        __instance.StartCoroutine(__instance.Move(pl.data.playerVel, target));
                        PlaySpawnSound(__instance, sp, pl.transform);
                    }
                    return false;
                }
                catch (Exception ex)
                {
                    // MovePlayers runs inside MapManager's map-load coroutine,
                    // which is the round-transition critical path - a throw
                    // here is the #45/#85 class of stall. Degrade to vanilla
                    // placement rather than killing the transition.
                    Plugin.Log.LogWarning($"[FFA-SCALE] MovePlayers: {ex.Message}");
                    return true;
                }
            }
        }

        /// <summary>
        /// Bugs #133/#134: rope-hung crates and saws fell at round start on
        /// scaled FFA maps.
        ///
        /// Vanilla replaces every authored physics piece with a networked copy
        /// AFTER the map has entered: the master calls PhotonNetwork.Instantiate
        /// at the placeholder's world position (correct — the placeholder is a
        /// scaled child), and PhotonMapObject.Start re-parents the copy under
        /// the map root with worldPositionStays: true. worldPositionStays
        /// preserves world SCALE as well as position, so the copy keeps its
        /// ORIGINAL prefab world scale (not generally 1 — observed 2, 5,
        /// 3.1179) while every authored sibling carries the extra f — the
        /// networked piece is (f-1)/f smaller than the placeholder it replaced.
        ///
        /// MapObjet_Rope then attaches by Collider2D.OverlapPoint(endpoint)
        /// over map.allRigs (captured after the placeholders are destroyed, so
        /// only the undersized copies remain). The endpoint sits at f*authored,
        /// the copy's collider extents at 1*authored around a correct centre:
        /// a rope endpoint authored within ~(f-1)/f of the collider edge
        /// misses. ONE missed endpoint is enough to leave that piece
        /// jointless (the level32 saw case: the box end still attaches, the
        /// saw end misses, the saw falls); both missed destroys the rope
        /// outright (the level41 crate case). Three frames later the copy's
        /// physics enables with no joint and the master's piece free-falls,
        /// which NetworkPhysicsObject syncs to everyone (non-owner copies
        /// have gravityScale=0 on rope maps — the fall always originates on
        /// the master). Codex extracted the serialized scene data and proved
        /// the two reported cases cross the miss threshold exactly between
        /// f=1.03 (v1.35.0) and f=1.06 (v1.35.2): level41 crate margin
        /// +0.0044 -> -0.0099, level32 saw +0.0271 -> -0.0056; with this fix
        /// both are comfortably inside at 1.06. A few tight corner
        /// attachments were already failing at 1.03.
        ///
        /// Fix at the root: give the copy the map's factor. Multiply — not set
        /// to one — so the original prefab scale is preserved. localScale is
        /// multiplied while the body is still simulated=false (Start set
        /// that), so the fixtures bake at the right size when IGo enables
        /// physics. Positions need no correction: worldPositionStays already
        /// preserved the correct scaled world pos. Mixed versions: scale is
        /// never serialized, so an unpatched client keeps smaller colliders —
        /// never WORSE than today's all-old behaviour, but fold this into the
        /// staged MIN_MOD_VERSION raise for full consistency (Codex find 2).
        /// </summary>
        /// <summary>Capability key: this client rescales networked map objects
        /// on scaled FFA maps. Published as a PLAYER prop pre-join (rides the
        /// Photon Player record, so it is visible to every client from the
        /// moment the player is — the #79-family pre-join pattern).</summary>
        public const string ScaleCapabilityProp = "cr_msv2";

        /// <summary>True when the CURRENT master client advertises the
        /// rescale capability. The networked pieces are simulated by the
        /// MASTER and streamed to everyone else, so the master's geometry is
        /// the only one that may define collider sizes: a patched peer
        /// rescaling under an unpatched master gets copies 6% larger than the
        /// authoritative simulation, and every NetworkPhysicsObject snap then
        /// fights local depenetration — Sid's "boxes are vibrating" report,
        /// live, the day this patch first ran on one machine in a 1.35.2
        /// lobby.
        ///
        /// EVERY player must advertise, not just the current master (bug #140
        /// analysis): the gate is evaluated once per piece at
        /// PhotonMapObject.Start and is never revisited, so a master HANDOFF
        /// mid-map silently invalidates a master-only decision — pieces stay
        /// scaled on patched peers while an unpatched client takes over the
        /// authoritative simulation, reproducing the vibration. Sid's own
        /// 4-hour session contained two genuine handoffs, so this is reachable,
        /// not theoretical. Requiring the whole room makes any successor master
        /// patched BY CONSTRUCTION.
        ///
        /// Degradation is deliberate and safe in both directions: a mixed room
        /// scales nothing (exactly today's shipped behaviour — ropes still
        /// break there, no new symptom), and an unpatched player who joins
        /// mid-map keeps SMALLER colliders for the remainder of that one map,
        /// which overlap less rather than more — the benign direction. The next
        /// map load re-evaluates and the whole room agrees again.</summary>
        private static bool RoomAdvertisesScaleCapability()
        {
            try
            {
                if (PhotonNetwork.OfflineMode) return true;
                // Capability consensus over FIGHTERS only (census): a
                // spectator publishes no scale capability and must not
                // disable map scaling room-wide.
                var players = RoomActors.ActiveFighters();
                if (players == null || players.Length == 0) return false;
                foreach (var p in players)
                {
                    if (p == null) return false;
                    var props = p.CustomProperties;
                    if (props == null || !props.ContainsKey(ScaleCapabilityProp)) return false;
                }
                return true;
            }
            catch { return false; }
        }

        [HarmonyPatch(typeof(PhotonMapObject), "Start")]
        class PhotonMapObject_Start_FfaScale_Patch
        {
            // One aggregate log line per map load (Codex find 4: per-object
            // INFO on a 77-object map over a long sitting is thousands of
            // redundant lines).
            private static int lastLogMapId = int.MinValue;
            private static int lastSkipLogMapId = int.MinValue;

            static void Postfix(PhotonMapObject __instance)
            {
                try
                {
                    float f = CurrentFactor;
                    if (f <= 1.001f || !FfaMode.EngineActive()) return;
                    if (__instance == null || !__instance.photonSpawned) return;

                    var t = __instance.transform;
                    int mapId = 0;
                    try { mapId = t.parent != null ? t.parent.GetInstanceID() : 0; }
                    catch { }

                    if (!RoomAdvertisesScaleCapability())
                    {
                        if (mapId != lastSkipLogMapId)
                        {
                            lastSkipLogMapId = mapId;
                            Plugin.Log.LogInfo(
                                "[FFA-SCALE] not every client in the room has the rescale capability — networked map objects stay vanilla-scaled this map");
                        }
                        return;
                    }

                    t.localScale = new Vector3(
                        t.localScale.x * f, t.localScale.y * f, t.localScale.z);

                    if (mapId != lastLogMapId)
                    {
                        lastLogMapId = mapId;
                        Plugin.Log.LogInfo(
                            $"[FFA-SCALE] networked map objects rescaled x{f:F2} (logged once per map)");
                    }
                }
                catch (Exception ex)
                {
                    Plugin.Log.LogWarning($"[FFA-SCALE] PhotonMapObject.Start: {ex.Message}");
                }
            }
        }

        [HarmonyPatch(typeof(OutOfBoundsHandler), "LateUpdate")]
        class OutOfBoundsHandler_FfaScale_Patch
        {
            static bool Prefix(OutOfBoundsHandler __instance)
            {
                try
                {
                    float f = CurrentFactor;
                    if (f <= 1.001f || !FfaMode.EngineActive()) return true;

                    Vector3 GetPoint(Vector3 p)
                    {
                        float x = Mathf.Lerp(-35.56f * f, 35.56f * f, p.x);
                        float y = Mathf.Lerp(-20f * f, 20f * f, p.y);
                        return new Vector3(x, y, 0f);
                    }

                    if (!__instance.data)
                    {
                        UnityEngine.Object.Destroy(__instance.gameObject);
                    }
                    else
                    {
                        if (!__instance.data.playerVel.simulated || !__instance.data.isPlaying)
                            return false;

                        float x = Mathf.InverseLerp(
                            -35.56f * f, 35.56f * f, __instance.data.transform.position.x);
                        float y = Mathf.InverseLerp(
                            -20f * f, 20f * f, __instance.data.transform.position.y);
                        Vector3 vector = new Vector3(x, y, 0f);
                        vector = new Vector3(
                            Mathf.Clamp(vector.x, 0f, 1f),
                            Mathf.Clamp(vector.y, 0f, 1f),
                            vector.z);
                        __instance.almostOutOfBounds = false;
                        __instance.outOfBounds = false;
                        if (vector.x <= 0f || vector.x >= 1f ||
                            vector.y >= 1f || vector.y <= 0f)
                        {
                            __instance.outOfBounds = true;
                        }
                        else if (vector.x < __instance.warningPercentage ||
                                 vector.x > 1f - __instance.warningPercentage ||
                                 vector.y > 1f - __instance.warningPercentage ||
                                 vector.y < __instance.warningPercentage)
                        {
                            __instance.almostOutOfBounds = true;
                            if (vector.x < __instance.warningPercentage) vector.x = 0f;
                            if (vector.x > 1f - __instance.warningPercentage) vector.x = 1f;
                            if (vector.y < __instance.warningPercentage) vector.y = 0f;
                            if (vector.y > 1f - __instance.warningPercentage) vector.y = 1f;
                        }

                        __instance.counter += TimeHandler.deltaTime;
                        if (__instance.almostOutOfBounds && !__instance.data.dead)
                        {
                            __instance.transform.position = GetPoint(vector);
                            __instance.transform.rotation = Quaternion.LookRotation(
                                Vector3.forward,
                                -(__instance.data.transform.position -
                                  __instance.transform.position));
                            if (__instance.counter > 0.1f)
                            {
                                __instance.counter = 0f;
                                __instance.warning.Play();
                            }
                        }

                        if (!__instance.outOfBounds || __instance.data.dead) return false;
                        __instance.data.sinceGrounded = 0f;
                        __instance.transform.position = GetPoint(vector);
                        __instance.transform.rotation = Quaternion.LookRotation(
                            Vector3.forward,
                            -(__instance.data.transform.position -
                              __instance.transform.position));
                        if (__instance.counter > 0.1f && __instance.data.view.IsMine)
                        {
                            __instance.counter = 0f;
                            if (__instance.data.block.IsBlocking())
                            {
                                __instance.rpc.CallFunction("ShieldOutOfBounds");
                                __instance.data.playerVel.velocity *= 0f;
                                __instance.data.healthHandler.CallTakeForce(
                                    __instance.transform.up * 400f *
                                    __instance.data.playerVel.mass,
                                    ForceMode2D.Impulse,
                                    forceIgnoreMass: false,
                                    ignoreBlock: true);
                                __instance.data.transform.position =
                                    __instance.transform.position;
                            }
                            else
                            {
                                __instance.rpc.CallFunction("OutOfBounds");
                                __instance.data.healthHandler.CallTakeForce(
                                    __instance.transform.up * 200f *
                                    __instance.data.playerVel.mass,
                                    ForceMode2D.Impulse,
                                    forceIgnoreMass: false,
                                    ignoreBlock: true);
                                __instance.data.healthHandler.CallTakeDamage(
                                    51f * __instance.transform.up,
                                    __instance.data.transform.position,
                                    null,
                                    null,
                                    lethal: true,
                                    HealthHandler.DamageSource.OutOfBounds);
                            }
                        }
                    }

                    return false;
                }
                catch (Exception ex)
                {
                    Plugin.Log.LogWarning($"[FFA-SCALE] OutOfBounds: {ex.Message}");
                    return true;
                }
            }
        }
    }
}
