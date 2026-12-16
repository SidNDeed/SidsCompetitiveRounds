// PoisonSync.cs — victim-authoritative damage-over-time ticks (bug reports #143, #151).
//
// ─────────────────────────────────────────────────────────────────────────────
// THE PROBLEM
//
// Vanilla runs poison as a LOCAL SIMULATION ON EVERY CLIENT. RayHitPoison
// .DoHitEffect executes per replica and each starts its own DamageOverTime
// coroutine; every tick calls HealthHandler.DoDamage(..., ignoreBlock: false),
// which early-returns while THAT replica sees the victim blocking. Block
// activation reaches replicas at different moments (the owner's input fires
// TryBlock; SyncPlayerMovement relays RPCAO_DoBlock to Others, and vanilla can
// delay that by 200ms via delayOtherActions, plus latency). Replicas therefore
// disagree about which ticks landed. data.health is never networked and
// `damageDealt += dpt` runs BEFORE the blockable call, so a dropped tick is
// permanent and never reconciles. That is the ghost-HP desync.
//
// v1.34.5 bought agreement by forcing ignoreBlock = true on every healthRemoval
// tick (VanillaFixes.PoisonGhostPatch). Everyone agreed; blocking stopped
// negating poison at all (#143). Sid has asked for both properties at once.
//
// ─────────────────────────────────────────────────────────────────────────────
// THE DESIGN — "Victim-Keyed Authority"
//
// The victim's own client is the only one that knows its block window with no
// network translation, so it is the authority. It runs the ONLY damage
// coroutine, decides blocked/not-blocked per tick, and publishes each verdict.
// Every client — INCLUDING THE AUTHORITY — applies damage only when that
// published verdict arrives. "The event is the sole commit path" is what stops
// the authority double-applying, and it means a lost packet delays damage
// rather than diverging it (events are reliable, so it arrives).
//
// A blocked tick is CONSUMED, not deferred: vanilla does `damageDealt += dpt`
// BEFORE the blockable call, so blocking permanently erases that slice and the
// poison still ends at its original time. Sid confirmed that reading.
//
// ─────────────────────────────────────────────────────────────────────────────
// WHY THERE IS NO ACTIVATION BARRIER — and why one is not needed
//
// The previous attempt published the mode as a ROOM property decided by the
// master, and was shipped INERT because that is only EVENTUALLY consistent: at
// game start client A could already see AUTH while B still saw nothing, so A
// suppressed its local DOT for a victim publishing no verdicts (or B ran a
// local DOT for a victim whose verdicts A was obeying). Health divergence —
// strictly worse than the compromise it replaced. A proposal/ACK handshake does
// NOT fix that; it just moves the same race onto the "now ACTIVE" broadcast.
//
// So the room-global mode is gone. The protocol selector is a per-player
// property that is DELIVERED INSIDE THE SAME PHOTON OPERATION THAT CREATES THE
// VICTIM'S Player OBJECT:
//
//   * staged BEFORE joining (a pure local Merge — Player.SetCustomProperties
//     takes the RoomReference == null && IsLocal branch and sends nothing), then
//     snapshotted by LoadBalancingClient into the join op as parameter 249;
//   * a client that joins LATER reads it out of the join RESPONSE, in
//     ReadoutProperties for every actor, before OnJoinedRoom fires;
//   * a client already present reads it from EV_JOIN, where CreatePlayer is
//     called WITH the property hashtable — the Player object is constructed
//     with it — before OnPlayerEnteredRoom fires.
//
// Handling a stream on victim V requires V's PhotonView to exist locally, which
// requires having processed V's EV_JOIN. Therefore every client that can act on
// V has necessarily held cap(V) for the entire preceding lifetime of the room.
//
// The mode is not "observed at the same instant" — it is NOT OBSERVABLE BEFORE
// USE, which is strictly stronger and is why this is not the failed handshake
// one level down. There is no epoch, no master, no per-game latch, and nothing
// to re-evaluate — which makes learnings #138 (StartGame skips rematches), #143
// (PlayerJoined re-enters StartGame) and #273 (a master-keyed gate goes stale
// mid-map) inapplicable here rather than merely handled.
//
// Consequence: V never writes the property in-room, so it is immutable for the
// room's lifetime. NEVER add an in-room SetCustomProperties for it.
//
// ─────────────────────────────────────────────────────────────────────────────
// MIXED LOBBIES — HonorBlock()
//
// A client cannot make an unpatched peer stop its local coroutine or honour a
// verdict. So the victim decides whether to HONOUR its own block, per tick:
//
//   * Every peer capable  -> honour. Full protocol; blocking negates ticks and
//     every client applies the identical committed set.
//   * Some peer incapable, in a MOD-ISSUED room -> do NOT honour; publish every
//     tick blocked=false. That peer is running PoisonGhostPatch's forced
//     ignoreBlock, so it applies the full set; capable observers apply the full
//     set from events; the victim applies the full set from its own echo. Same
//     tick SET as v1.35.5 (about one round-trip later, and health converges
//     exactly at stream end).
//   * Some peer incapable, in a PRIVATE room-code game -> honour anyway.
//     PoisonGhostPatch does NOT run there (#151), so that peer is block-AWARE
//     and lands on nearly the same set as the victim; divergence is boundary
//     ticks. Publishing blocked=false instead would make them disagree on the
//     ENTIRE blocked set — strictly worse.
//
// HonorBlock is read by NOBODY but the victim, so a wrong answer cannot
// desynchronise any client's DECISION — it can only shade which verdicts get
// published, which everyone then obeys identically. Its conservative direction
// is therefore free, which is what makes a 3s roster quarantine affordable.
//
// Rollout property, and it is the point: because the fallback is PER-VICTIM
// rather than per-room, this needs no coordination. The moment a room happens
// to contain only patched clients, blocking starts negating poison in it.
//
// ─────────────────────────────────────────────────────────────────────────────
// OUTER SAFETY BOUND
//
// PlayerManager.Move ends with `data.isPlaying = true; data.healthHandler
// .Revive();` and Revive() does health = MaxHealth, dot.StopAllCoroutines() and
// Block.sinceBlock = +Infinity. MovePlayers runs that for EVERY player on EVERY
// client, and RevivePlayers() does the same in both transition paths. NOTHING
// this file can produce survives a round boundary. That is load-bearing.

using HarmonyLib;
using ExitGames.Client.Photon;
using Photon.Pun;
using Photon.Realtime;
using System;
using System.Collections;
using System.Collections.Generic;
using System.Reflection;
using UnityEngine;

namespace CompetitiveRounds
{
    internal static class PoisonSync
    {
        // ── Protocol identity ─────────────────────────────────────────────
        //
        // The KEY carries the protocol version. cr_pois1 meant "I speak the
        // room-global-mode protocol" and must NEVER be reused — a client
        // advertising that key answers a different question. Additive wire
        // fields are fine within a key because unknown trailing elements are
        // ignored by the length checks below, and unknown kinds are dropped.
        //
        // cr_pois3 (convergence v3, bugs 406/407) is ADDITIVE: it is staged in
        // the same pre-join write as CapabilityProp (cr_pois4), needs no MIN_MOD_VERSION raise,
        // and is read per decision. v3 adds a room-common life epoch on the
        // stream (TYPE 6 LIFE), an end-of-stream catch-up (TYPE 3),
        // the drill-window start claim (TYPE 2) and the activation handshake
        // (TYPE 4/5). The header and ticks stay today's bytes to everyone;
        // the life epoch rides its own LIFE message (TYPE 6). A victim opens a
        // v3 stream (its LIFE message at the start; its summary at the end, to
        // the LIFE addressees still present and to actors acknowledged since),
        // and a seat sends or accepts a claim, only while V3On() holds
        // (amendment A2b): the current master's activation over
        // exactly the fighters this seat sees, every fighter carrying integer
        // cr_pois3=1 and acknowledged, no join, leave or cr_pois3 change
        // observed since. Rooms stay open. Every v3-only message is addressed
        // to named, acknowledged (or, for the handshake, cr_pois3-carrying)
        // actors, so an actor not yet seen to join never receives one; a
        // header without its LIFE message is handled by today's path.
        internal const string CapabilityProp = "cr_pois4";   // bug 472 r3: was cr_pois2, the key older builds read
        internal const string CapabilityPropV3 = "cr_pois3";
        /// <summary>Bug 472 r1: "my machine forces the v1.35.4 ghost bypass on
        /// my own body when it is an incapable victim". 1 only while
        /// PoisonGhostPatch attached and the mod is enabled; revoked with
        /// CapabilityProp. The fallback acts for a victim only when its owner
        /// carries it AND the room's published verdict is 1, so every machine
        /// that simulates that victim forces the same bypass.</summary>
        internal const string GhostCapabilityProp = "cr_pghost1";
        /// <summary>Set by PoisonGhostPatch's cleanup, only when it attached (#83).</summary>
        internal static bool GhostLive;
        /// <summary>Bug 472: set by PoisonWholeRoomStartPatch's cleanup, only
        /// when it attached. A machine that cannot reset the verdict at game
        /// start would carry the last game's verdict into the next game's first
        /// point, so it does not advertise CapabilityProp (cr_pois4) at all:
        /// staging requires VerdictPatchesLive, which includes this flag.</summary>
        internal static bool StartLive;
        private const int CapabilityValue = 1;
        private const byte EventCode = 47;          // Photon custom codes are 0-199
        private const byte Protocol = 2;

        // ── THERE IS NO WATCHDOG. This is deliberate; do not add one back. ──
        //
        // Two review rounds were spent on a watchdog that let a replica give up
        // on a silent victim and apply the stream locally. It is not
        // implementable, for a reason that is structural rather than a tuning
        // problem: an observer CANNOT DISTINGUISH "the victim stalled and its
        // header is late" from "the victim started a new stream". Both arrive as
        // a header stamped after the observer gave up. Round 1 caught the late
        // header double-applying the stream; the fix stamped the stream's START
        // instead of its publish time — and round 2 correctly pointed out there
        // is no yield between those two statements, so they are the SAME INSTANT
        // and the fix was vacuous. A doubled stream is not a cosmetic error:
        // HealthHandler.DoDamage RPCs RPCA_Die to ALL from ANY replica whose
        // local health crosses zero, with no ownership check, so an over-damaged
        // observer ends the round for the whole room.
        //
        // What a watchdog was supposed to buy — bounding a modified client that
        // advertises capability and then publishes nothing — it never actually
        // bought: such a client only has to publish ONE verdict per stream to
        // stamp liveness and disarm it, then go quiet.
        //
        // Every honest way a capable victim can stop publishing is ALREADY
        // covered without one:
        //   * disconnects -> its GameObject is Photon-destroyed, ShadowDot exits
        //     on view == null;
        //   * dies -> RPCA_Die is an All-RPC and calls dot.StopAllCoroutines() on
        //     every client, killing the shadow too;
        //   * its patch failed to attach -> it never staged CapabilityProp, so
        //     CapableVictim is false and no shadow ever starts;
        //   * it hitches -> the verdicts are LATE, not absent, and they arrive.
        //
        // If a victim does go permanently silent, nobody applies that stream —
        // including the victim, which commits on its own echo. Everyone agrees on
        // "no damage". Under-damage, but CONSISTENT, which is the property that
        // matters and the one the ship criterion is written about.
        //
        // The residual cheat surface is handled by DETECTION instead, and the
        // guarantee is narrower than it first looks — state it precisely rather
        // than let the next reader assume more:
        //
        //   * DETECTED: a victim that goes WHOLLY silent. Liveness is tracked per
        //     ACTOR (_lastHeardServerTs), so this is an actor-level property.
        //   * NOT DETECTED: selective suppression. A victim with two concurrent
        //     streams — trivially reachable, since Decay routes every direct hit
        //     through the DoT path at 0.25s intervals — can publish stream A
        //     honestly while suppressing stream B, and A's verdicts keep B's
        //     observer quiet.
        //
        // Per-STREAM keying would not close that: one forged verdict per stream
        // disarms a per-stream detector too, for the same zero damage and zero
        // log, so it would buy one packet of friction in exchange for putting
        // per-stream correlation bookkeeping back into a coroutine that rounds 1
        // and 2 proved expensive to keep. If selective-suppression detection is
        // ever wanted, the sound place is an aggregate comparison (streams
        // scheduled by observers vs headers ever received per victim) reported to
        // the server, not a per-shadow timer that can only emit a log line.
        //
        // A log line cannot desynchronise anything, which is the whole reason
        // this is the entire extent of the mechanism.
        private const int SilenceReportMs = 1500;

        // A roster change (someone joined or left) may not have propagated to
        // us yet, so for a short window after one we refuse to honour block.
        // Conservative here is free — see the HonorBlock note in the header.
        private const float RosterQuarantineSeconds = 3f;

        // ── Capability: staged once, pre-join, never written in-room ───────

        /// <summary>Set by PoisonDotSchedulerPatch's Harmony cleanup only when the
        /// patch actually attached. Learning #83: a diagnostic — or in this case an
        /// entire authority — can silently fail to attach. Advertising an authority
        /// we cannot deliver would make every peer wait on verdicts we never send,
        /// manufacturing the exact ghost-HP bug this file exists to remove.</summary>
        internal static bool PatchesLive;

        /// <summary>Every patch v3 depends on, each flag set by that class's own
        /// Harmony cleanup only when the whole class attached (#83; Plugin
        /// patches class by class and goes on after a failure, so a class that
        /// failed leaves its flag false): the scheduler (PatchesLive), the RPC
        /// send-stamp bracket, the ProjectileHit.Hit bracket, the
        /// RayHitPoison.DoHitEffect arm, the Phoenix boundary, the RPCA_Die
        /// catch-up flush, the point boundary (PoisonPointBoundaryPatch) and the
        /// revive fence (PoisonReviveFencePatch), plus the DoDamage room-rule
        /// gate whose predicate the correction funnel shares (DamageRulesGate:
        /// without its prefix a regular tick and a corrective one would follow
        /// different rules). A seat advertises cr_pois3=1, and uses v3 (V3On,
        /// its acknowledgement), only while every one is live. The source check
        /// test_poison_convergence_client.check_v3_live_names_every_dependency
        /// derives this set from the code.</summary>
        internal static bool RpcStampLive, HitBracketLive, PoisonArmLive, PhoenixBoundaryLive, DeathFlushLive,
            PointBoundaryLive, ReviveFenceLive;
        internal static bool V3PatchesLive
        {
            get
            {
                return PatchesLive
                    && RpcStampLive
                    && HitBracketLive
                    && PoisonArmLive
                    && PhoenixBoundaryLive
                    && DeathFlushLive
                    && PointBoundaryLive
                    && ReviveFenceLive
                    && VanillaFixSupport.IsAttached("DamageRulesGate");
            }
        }

        /// <summary>The v3 dependencies that did not attach, for the boot line.</summary>
        private static string V3PatchesMissing()
        {
            var m = new List<string>();
            if (!PatchesLive) m.Add("PoisonDotScheduler");
            if (!RpcStampLive) m.Add("PoisonRpcStamp");
            if (!HitBracketLive) m.Add("PoisonHitBracket");
            if (!PoisonArmLive) m.Add("PoisonArm");
            if (!PhoenixBoundaryLive) m.Add("PoisonPhoenixBoundary");
            if (!DeathFlushLive) m.Add("PoisonDeathFlush");
            if (!PointBoundaryLive) m.Add("PoisonPointBoundary");
            if (!ReviveFenceLive) m.Add("PoisonReviveFence");
            if (!VanillaFixSupport.IsAttached("DamageRulesGate")) m.Add("DamageRulesGate");
            return m.Count == 0 ? "none" : string.Join(",", m.ToArray());
        }

        private static bool _staged;
        private static bool _stageFailedPermanently;
        private static bool _deferLogged;
        private static int _stateWaitLines;

        /// <summary>Stage the capability property BEFORE ever joining a room, so it
        /// rides the join operation itself. Called from Plugin.Awake (after Harmony
        /// patching, so PatchesLive is known) and retried from the persistent tick.
        ///
        /// The two state rules here are load-bearing:
        ///
        ///  * REFUSE while in a room. An in-room write is a network op that arrives
        ///    on peers at some later time — exactly the eventual-consistency hole
        ///    this design exists to avoid.
        ///  * Retry only from an IDLE client state. `!InRoom` is ALSO true mid-join,
        ///    and a merge landing after LoadBalancingClient snapshots
        ///    enterRoomParamsCache but before room entry would be present locally
        ///    and NEVER delivered to peers — a silently false-capable client, which
        ///    is the worst state this protocol can be in. The idle set is
        ///    Disconnected, PeerCreated, ConnectedToMasterServer and JoinedLobby:
        ///    the first two provably precede any connect, and in the other two no
        ///    join is in flight, so a local merge rides the next join op's own
        ///    snapshot. The first two ALONE were correct only while this staged at
        ///    Awake; see the gate itself for why the post-verdict tick made them a
        ///    trap.</summary>
        internal static void StageCapability(string source)
        {
            try
            {
                if (_staged || _stageFailedPermanently) return;
                if (!PatchesLive || !VerdictPatchesLive)
                {
                    _stageFailedPermanently = true;
                    Plugin.Log.LogError("[POISON-CAP] scheduler or a verdict patch did NOT attach (missing: "
                        + VerdictPatchesMissing() + ") — "
                        + "authoritative poison disabled for this session (falling back to v1.35.5 behaviour)");
                    return;
                }

                // AND NOT BEFORE THE COMPATIBILITY VERDICT. Awake stages this, and
                // the verdict lands about three seconds later; a seat that joined a
                // room inside that window and was then disabled could only withdraw
                // the advertisement with an IN-ROOM write, the racy path this
                // protocol forbids. The tick retry above runs only after
                // DoInitialize, so the verdict is always in by the time it stages —
                // this gate closes the Awake path, and only that one. Deliberately
                // BELOW the PatchesLive arm so the loud "did NOT attach" failure
                // still fires at Awake rather than a few seconds later (#83).
                // Swept here although the review flagged cr_dc2 and cr_saw1: a flag
                // names a line and the defect is the operation (#432).
                if (!Plugin.compatCheckComplete)
                {
                    if (!_deferLogged)
                    {
                        _deferLogged = true;
                        Plugin.Log.LogInfo("[POISON-CAP] deferred staging " + CapabilityProp
                            + " (" + source + ") — the compatibility verdict is not in yet; "
                            + "the first post-verdict tick stages it");
                    }
                    return;
                }

                if (PhotonNetwork.InRoom)
                {
                    Plugin.Log.LogError("[POISON-CAP] refusing to stage while in a room ("
                        + source + ") — an in-room write is the racy path this protocol forbids");
                    return;
                }

                // Disconnected/PeerCreated alone was the right set while this staged
                // at Awake and nowhere else. It became a trap the moment the gate
                // above moved staging to the first POST-VERDICT tick: the verdict
                // lands about three seconds in, by which time ROUNDS is normally
                // sitting on the master server or in the lobby. Those two states are
                // equally safe — no join is in flight, and the local merge rides the
                // next join op's snapshot — but the old pair excluded them, so every
                // tick from then on returned here, _deferLogged had already been
                // spent on the deferral line, and the capability never staged for the
                // whole session with nothing in the log saying so. The three siblings
                // that were always tick-staged (GrowNormalize, SawTargetSync,
                // DcReportSync) admit all four; this one now matches them (#432 — the
                // flag named a line, the defect was the operation).
                ClientState st = PhotonNetwork.NetworkClientState;
                if (st != ClientState.Disconnected && st != ClientState.PeerCreated
                    && st != ClientState.ConnectedToMasterServer && st != ClientState.JoinedLobby)
                {
                    // Bounded, and deliberately NOT sharing _deferLogged: a silent
                    // return is exactly how the failure above stayed invisible. This
                    // line is the only thing that tells "still waiting for a clean
                    // moment" apart from "staged" in a bundle.
                    if (_stateWaitLines < 3)
                    {
                        _stateWaitLines++;
                        Plugin.Log.LogInfo("[POISON-CAP] holding " + CapabilityProp + " (" + source
                            + ") — client state is " + st + ", which may be mid-join; a later tick "
                            + "stages it from an idle state ("
                            + _stateWaitLines.ToString(System.Globalization.CultureInfo.InvariantCulture)
                            + "/3)");
                    }
                    return;
                }

                var local = PhotonNetwork.LocalPlayer;
                if (local == null) return;

                // cr_pois3 rides the SAME hashtable, so the two keys arrive
                // together in the join op. It is 1 only when every v3 patch
                // attached (V3PatchesLive): a seat that cannot stamp the epoch,
                // record a point or revive fence, bracket the hit, arm the
                // claim, flush a stopped stream or refuse a tick by the room
                // rules must read as v3-incapable.
                int v3 = V3PatchesLive ? CapabilityValue : 0;
                local.SetCustomProperties(new ExitGames.Client.Photon.Hashtable
                {
                    { CapabilityProp, CapabilityValue },
                    { CapabilityPropV3, v3 },
                    { GhostCapabilityProp, GhostLive ? CapabilityValue : 0 }
                });
                _staged = true;
                Plugin.Log.LogInfo("[POISON-CAP] staged " + CapabilityProp + "=" + CapabilityValue
                    + " " + CapabilityPropV3 + "=" + v3
                    + " pre-join (" + source + ", state=" + st + "); v3 can activate in an open room: "
                    + (v3 == CapabilityValue ? "yes (acknowledged fighters)" : "no (a v3 patch did not attach)")
                    + "; v3 patches missing: " + V3PatchesMissing());
            }
            catch (Exception ex)
            {
                _stageFailedPermanently = true;
                Plugin.Log.LogError("[POISON-CAP] staging failed, authoritative poison disabled "
                    + "for this session: " + ex.Message);
            }
        }

        /// <summary>Withdraw the advertisement. Called when the compat check disables
        /// the mod, which happens after Awake has already staged it. Peers must stop
        /// treating us as an authority, or they will suppress their own simulation of
        /// our damage-over-time and wait for verdicts we will never send.</summary>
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
                    { CapabilityProp, 0 },
                    { CapabilityPropV3, 0 },
                    { GhostCapabilityProp, 0 }
                });
                Plugin.Log.LogWarning("[POISON-CAP] revoked " + CapabilityProp + " and " + CapabilityPropV3
                    + " — mod disabled, falling back to vanilla poison entirely");
            }
            catch (Exception ex) { Plugin.Log.LogWarning("[POISON-CAP] revoke failed: " + ex.Message); }
        }

        // Memoised per (room, actor). Actor numbers are per-room, so the cache
        // must be dropped whenever the room changes.
        private static string _capRoom = "";
        private static readonly Dictionary<int, bool> _capCache = new Dictionary<int, bool>();

        /// <summary>Does this view's OWNER speak the authoritative protocol?
        ///
        /// THE ONE INPUT that decides every client's protocol branch. It is a pure
        /// function of a property delivered with the owner's Player object, so every
        /// client — including the owner itself — computes the same answer at every
        /// instant at which it could act. The victim deliberately reads its OWN
        /// capability through this same accessor rather than a private bool, so
        /// "am I authoritative" and "is V authoritative" are literally the same read
        /// of the same delivered value.</summary>
        internal static bool CapableVictim(PhotonView view)
        {
            try
            {
                // If OUR scheduler patch did not attach we cannot participate at
                // all, so every victim must read as incapable to us. That is not a
                // semantic muddle — it is the only self-consistent answer: staging
                // is gated on the same flag, so peers already treat us as incapable,
                // and PoisonGhostPatch must fall through to its v1.35.5 behaviour
                // rather than deferring to a protocol we are not running. Without
                // this, a failed attach means we run vanilla's DoT loop AND apply
                // every committed verdict — 2x damage on this client.
                if (!PatchesLive) return false;
                // Same reasoning for the compat kill-switch. Plugin.modDisabled is
                // set from Update() when another plugin is detected, which is AFTER
                // Awake staged our capability — and modDisabled also stops the tick
                // that calls Hook(), so such a client would advertise authority,
                // suppress vanilla through the scheduler, and never subscribe to its
                // own commit path. Its own poison would then apply on every screen
                // but its own. Reading every victim as incapable puts us fully back
                // on vanilla; RevokeCapability() below stops peers waiting on us.
                if (Plugin.modDisabled) return false;
                if (!PhotonNetwork.InRoom || PhotonNetwork.OfflineMode) return false;
                if (view == null) return false;
                var owner = view.Owner;
                if (owner == null) return false;
                // Bug 472: the protocol replaces vanilla's damage over time only
                // under the room's PUBLISHED verdict (every fighter runs it),
                // which every machine applies at the same boundary. An unmodded
                // peer keeps its own vanilla simulation and can start a death
                // from it, so a mixed room stays on vanilla for every victim.
                if (!RoomVerdictOn()) return false;

                string room = PhotonNetwork.CurrentRoom != null ? (PhotonNetwork.CurrentRoom.Name ?? "") : "";
                if (room != _capRoom) { _capRoom = room; _capCache.Clear(); }

                bool cached;
                if (_capCache.TryGetValue(owner.ActorNumber, out cached)) return cached;

                bool ok = false;
                var props = owner.CustomProperties;
                object v;
                if (props != null && props.TryGetValue(CapabilityProp, out v) && v is int)
                    ok = ((int)v) == CapabilityValue;

                _capCache[owner.ActorNumber] = ok;
                return ok;
            }
            catch { return false; }
        }

        // ── Whole-room gate (bug 472): THE VERDICT RIDES THE BOUNDARY ──
        //
        // CapableVictim used to read only the victim OWNER's capability, so in
        // a room with an unmodded peer the protocol still replaced vanilla's
        // damage over time for every modded victim, while the unmodded peer
        // went on simulating vanilla's and could start the death from its own
        // copy (472). Review r1 refuted a verdict each machine latched for
        // itself; review r2 refuted a published room property applied at the
        // next boundary, because a property and the boundary call are not
        // ordered at a receiver.
        //
        // THE VERDICT. Whoever sends the point boundary (RPCA_NextRound: the
        // vanilla master, or FFA's sender, FfaMode.cs) and carries
        // CapabilityProp judges the room just before it sends: every
        // non-spectator in the replicated list carries CapabilityProp, and an
        // unreadable list or a fault judges 0. It sends that value as a
        // reliable event (VerdictEventCode) to the others, then the boundary
        // call itself, both from the same machine on the same channel, so a
        // receiver holds the verdict before it executes the boundary. THE
        // ORDERING IS INFERRED from Photon's per-channel reliable sequencing
        // from one sender, not read in server code: the event goes out with
        // SendOptions.SendReliable (reliable, channel 0); the boundary goes
        // through PhotonNetwork.RPC, whose SendOptions set Reliability = true
        // and leave Channel at its default 0 (PUN PhotonNetwork.cs:2742-2746),
        // raised as event 200 to the others before the local execution
        // (:2762-2764). Every RPCA_NextRound sender in this mod and the game
        // uses PhotonView.RPC with RpcTarget.All (GM_ArmsRace.cs:510,
        // FfaMode.cs:2106, TeamHoldWriter.cs:385), so every path is that
        // reliable channel-0 send. A path that sent it on another channel or
        // unreliably would break this claim. The sender
        // records its own value at once, because PUN executes an All RPC on the
        // sender inside the send.
        //
        // WHEN IT TAKES EFFECT. Each machine, at its own execution of the
        // boundary, applies the verdict it received from THAT boundary's
        // sender since the previous boundary, and with none it applies 0. So
        // an older or incapable sender, a lost send or a changed sender all
        // close to vanilla, and no machine changes mode between boundaries.
        // The game start sets 0 on every machine. The first point has no
        // RPCA_NextRound before it, so its boundary is the master's first
        // RPCA_CallInNewMapAndMovePlayers after the start, by the same rule
        // (IsFirstPointCallIn, PoisonFirstPointPatch); without it the first
        // point of every game would be vanilla.
        //
        // ENTRANTS. The boundary's sender writes the value it applied to the
        // room property InForceProp right after the call (and 0 at a game
        // start); a capable machine that applied 0 for want of a verdict also
        // writes 0 where the property reads 1, so a stale 1 does not outlive
        // an incapable sender. A machine adopts InForceProp when it joins and
        // keeps adopting its updates until a boundary has carried it a
        // verdict, so an entrant that joined between the event and the call
        // takes the value that follows them.
        internal const byte VerdictEventCode = 48;      // 47 the protocol, 49 the dance emotes
        internal const string InForceProp = "cr_pois_f";

        private static int _inForce;                    // 0 vanilla, 1 protocol
        private static int _nextValue = -1;             // -1: none received since the last boundary
        private static int _nextFrom = -1;              // the actor that sent it
        private static bool _awaitingEntry;             // joined: adopt InForceProp until a boundary carries a verdict
        private static bool _firstPointPending;         // a game started here: its first call-in carries the verdict
        private static string _verdictRoom = "";
        private static string _verdictLast = "";

        /// <summary>Set by the cleanups of the patches the verdict rides on,
        /// only when each attached (#83).</summary>
        internal static bool VerdictSendLive;
        internal static bool FirstPointLive;
        internal static bool VerdictPatchesLive
        {
            get { return StartLive && PointBoundaryLive && RpcStampLive && VerdictSendLive && FirstPointLive; }
        }

        private static string VerdictPatchesMissing()
        {
            var m = new List<string>();
            if (!StartLive) m.Add("PoisonWholeRoomStart");
            if (!PointBoundaryLive) m.Add("PoisonPointBoundary");
            if (!RpcStampLive) m.Add("PoisonRpcStamp");
            if (!VerdictSendLive) m.Add("PoisonVerdictSend");
            if (!FirstPointLive) m.Add("PoisonFirstPoint");
            return m.Count == 0 ? "none" : string.Join(",", m.ToArray());
        }

        /// <summary>The victim's OWNER forces the ghost bypass on its own body
        /// (GhostCapabilityProp, replicated with the owner's Player).</summary>
        internal static bool OwnerHasGhost(PhotonView view)
        {
            try
            {
                var owner = view != null ? view.Owner : null;
                object v;
                return owner != null && owner.CustomProperties != null
                    && owner.CustomProperties.TryGetValue(GhostCapabilityProp, out v)
                    && v is int && (int)v == CapabilityValue;
            }
            catch { return false; }
        }

        internal static bool RoomVerdictOn()
        {
            try
            {
                if (!PatchesLive || Plugin.modDisabled) return false;
                if (!PhotonNetwork.InRoom || PhotonNetwork.OfflineMode) return false;
                EnsureVerdictRoom();
                return _inForce == 1;
            }
            catch { return false; }
        }

        private static void EnsureVerdictRoom()
        {
            string room = PhotonNetwork.CurrentRoom != null ? (PhotonNetwork.CurrentRoom.Name ?? "") : "";
            if (room == _verdictRoom) return;
            ResetVerdict();
            _verdictRoom = room;
            AdoptOnJoin();
        }

        private static int ReadInForce(object raw)
        {
            if (!(raw is int)) return -1;
            int v = (int)raw;
            return v == 0 || v == 1 ? v : -1;
        }

        private static object RoomInForceRaw()
        {
            var room = PhotonNetwork.CurrentRoom;
            if (room == null || room.CustomProperties == null) return null;
            object raw;
            return room.CustomProperties.TryGetValue(InForceProp, out raw) ? raw : null;
        }

        /// <summary>Joining a room: the value in force there is adopted at
        /// once (room properties arrive with the join), and its updates are
        /// adopted until a boundary carries this machine a verdict.</summary>
        private static void AdoptOnJoin()
        {
            _awaitingEntry = true;
            int v = ReadInForce(RoomInForceRaw());
            SetInForce(v == 1 ? 1 : 0, "join (room value " + (v < 0 ? "absent" : v.ToString(System.Globalization.CultureInfo.InvariantCulture)) + ")");
        }

        /// <summary>Plugin.OnRoomPropertiesUpdate. Only an entrant still
        /// waiting for its first verdict adopts the value.</summary>
        internal static void OnRoomProps(ExitGames.Client.Photon.Hashtable changed)
        {
            try
            {
                if (changed == null || !changed.ContainsKey(InForceProp)) return;
                EnsureVerdictRoom();
                if (!_awaitingEntry) return;
                int v = ReadInForce(changed[InForceProp]);
                SetInForce(v == 1 ? 1 : 0, "entry update");
            }
            catch { }
        }

        private static void SetInForce(int value, string why)
        {
            if (value != _inForce || _verdictLast == "")
            {
                Plugin.Log.LogInfo("[POISON-CAP] verdict " + value + " (was " + _inForce + ") at " + why);
                _verdictLast = why;
            }
            _inForce = value;
        }

        private static bool HasCap(Photon.Realtime.Player p)
        {
            object v;
            return p != null && p.CustomProperties != null
                && p.CustomProperties.TryGetValue(CapabilityProp, out v) && v is int && (int)v == CapabilityValue;
        }

        private static bool LocalCapable()
        {
            return PatchesLive && !Plugin.modDisabled && HasCap(PhotonNetwork.LocalPlayer);
        }

        /// <summary>PoisonVerdictSendPatch: this machine is about to send a
        /// point boundary. Judge the room, send the verdict ahead of the call,
        /// and hold it as this machine's own next value. A send that fails
        /// holds 0, so this machine applies what the others will (none = 0).</summary>
        internal static void SendVerdictBeforeBoundary()
        {
            try
            {
                if (!PhotonNetwork.InRoom || PhotonNetwork.OfflineMode) return;
                EnsureVerdictRoom();
                var local = PhotonNetwork.LocalPlayer;
                if (local == null || !LocalCapable()) return;
                string detail;
                int v = JudgeAllCapable(out detail) ? 1 : 0;
                bool sent = false;
                try
                {
                    sent = PhotonNetwork.RaiseEvent(VerdictEventCode, new object[] { v },
                        new RaiseEventOptions { Receivers = ReceiverGroup.Others }, SendOptions.SendReliable);
                }
                catch { sent = false; }
                _nextValue = sent ? v : 0;
                _nextFrom = local.ActorNumber;
                Plugin.Log.LogInfo("[POISON-CAP] sent verdict " + v + " ahead of the boundary"
                    + (sent ? "" : " (send FAILED: holding 0)") + " (caps=" + detail + ")");
            }
            catch (Exception ex) { VanillaFixSupport.LogError("PoisonVerdictSend", ex); }
        }

        /// <summary>The verdict event's own receiver (Hook registers it beside OnEvent).</summary>
        private static void OnVerdictEventData(EventData e)
        {
            if (e.Code != VerdictEventCode) return;
            try { OnVerdictEvent(e.Sender, e.CustomData); } catch { }
        }

        /// <summary>The verdict event from another machine.</summary>
        private static void OnVerdictEvent(int sender, object data)
        {
            try
            {
                EnsureVerdictRoom();
                var a = data as object[];
                if (a == null || a.Length != 1 || !(a[0] is int)) return;
                int v = (int)a[0];
                if (v != 0 && v != 1) return;
                _nextValue = v;
                _nextFrom = sender;
            }
            catch { }
        }

        /// <summary>Every machine at its own execution of a point boundary
        /// sent by boundarySender: apply that sender's verdict, or 0 without
        /// one (an entrant still waiting keeps the room value, which the
        /// sender's property write follows). Then the entrant property.</summary>
        internal static void ApplyAtBoundary(int boundarySender)
        {
            try
            {
                if (!PhotonNetwork.InRoom || PhotonNetwork.OfflineMode) return;
                EnsureVerdictRoom();
                bool had = _nextValue >= 0 && boundarySender >= 0 && _nextFrom == boundarySender;
                int v = had ? _nextValue : 0;
                _nextValue = -1;
                _nextFrom = -1;
                _firstPointPending = false;   // every boundary ends the first-point window
                if (had) _awaitingEntry = false;
                else if (_awaitingEntry)
                {
                    Plugin.Log.LogInfo("[POISON-CAP] boundary from " + boundarySender
                        + " with no verdict received since joining: the room value " + _inForce + " stays until the sender's update");
                    return;
                }
                SetInForce(v, "point boundary from " + boundarySender + (had ? "" : " (no verdict from it: 0)"));
                PublishInForce(boundarySender, had);
            }
            catch (Exception ex) { VanillaFixSupport.LogError("PoisonVerdict", ex); }
        }

        /// <summary>The first point of a game has no RPCA_NextRound before it:
        /// each machine runs DoStartGame from its own PlayerJoined. Its carrier
        /// is the master's RPCA_CallInNewMapAndMovePlayers, sent to All at the
        /// end of DoStartGame (MapManager.CallInNewMapAndMovePlayers sends only
        /// from the master). A machine moves its players only after executing
        /// it (WaitForMapToBeLoaded, then MovePlayers), so it precedes that
        /// machine's first combat. WHILE THE START PICK PHASE RUNS (vanilla's
        /// pickPhase, true by default and never cleared by the mod; FFA's
        /// opening draw), the master sends it only after the start picks,
        /// which every fighter makes inside its own DoStartGame, after its
        /// ResetAtGameStart. Without a pick phase nothing orders a fighter's
        /// reset before the call-in: a machine whose reset comes after it
        /// runs the first point on 0, and agrees again from the first
        /// boundary, which ends the window (ApplyAtBoundary). Only the first
        /// call-in after a game start carries a verdict; later points keep
        /// RPCA_NextRound.</summary>
        internal static bool IsFirstPointCallIn(string method)
        {
            return _firstPointPending && method == "RPCA_CallInNewMapAndMovePlayers";
        }

        /// <summary>PoisonFirstPointPatch: this machine executed a call-in. A
        /// call with no PUN sender (FfaLateEntry's local re-run for an entrant)
        /// carries nothing and leaves the first point pending.</summary>
        internal static void NoteFirstCallIn(MapManager mm)
        {
            try
            {
                if (!_firstPointPending) return;
                var view = mm != null ? mm.GetComponent<PhotonView>() : null;
                int sender;
                if (view == null || !PoisonRpcStampPatch.TrySenderFor(view.ViewID, out sender)) return;
                _firstPointPending = false;
                ApplyAtBoundary(sender);
            }
            catch (Exception ex) { VanillaFixSupport.LogError("PoisonFirstPoint", ex); }
        }

        /// <summary>Every machine at game start: 0, and the entrant property.</summary>
        internal static void ResetAtGameStart()
        {
            try
            {
                if (!PhotonNetwork.InRoom || PhotonNetwork.OfflineMode) return;
                EnsureVerdictRoom();
                _nextValue = -1;
                _nextFrom = -1;
                _awaitingEntry = false;
                _firstPointPending = true;
                SetInForce(0, "game-start");
                if (!LocalCapable()) return;
                if (PhotonNetwork.IsMasterClient || ReadInForce(RoomInForceRaw()) == 1) WriteInForce(0);
            }
            catch (Exception ex) { VanillaFixSupport.LogError("PoisonVerdictStart", ex); }
        }

        private static void PublishInForce(int boundarySender, bool had)
        {
            if (!LocalCapable()) return;
            var local = PhotonNetwork.LocalPlayer;
            if (local != null && local.ActorNumber == boundarySender) { WriteInForce(_inForce); return; }
            if (!had && _inForce == 0 && ReadInForce(RoomInForceRaw()) == 1) WriteInForce(0);
        }

        private static void WriteInForce(int v)
        {
            var room = PhotonNetwork.CurrentRoom;
            if (room == null) return;
            room.SetCustomProperties(new ExitGames.Client.Photon.Hashtable { { InForceProp, v } });
        }

        private static bool JudgeAllCapable(out string detail)
        {
            detail = "";
            try
            {
                var list = RawNonSpectators();
                if (list == null) { detail = "unreadable"; return false; }
                if (list.Count == 0) { detail = "no fighters"; return false; }
                bool all = true;
                var parts = new List<string>(list.Count);
                foreach (var p in list)
                {
                    bool ok = HasCap(p);
                    if (!ok) all = false;
                    parts.Add(p.ActorNumber + ":" + (ok ? "y" : "n"));
                }
                detail = string.Join(",", parts.ToArray());
                return all;
            }
            catch (Exception ex) { detail = "error:" + ex.GetType().Name; return false; }
        }

        /// <summary>Every room edge (OnLeftRoom, OnDisconnected, OnJoinedRoom)
        /// and the polled room exit.</summary>
        internal static void ResetVerdict()
        {
            _inForce = 0;
            _nextValue = -1;
            _nextFrom = -1;
            _awaitingEntry = false;
            _firstPointPending = false;
            _verdictRoom = "";
            _verdictLast = "";
        }

        // ── Roster awareness (victim-private, feeds HonorBlock only) ───────
        private static bool _sawIncapablePeer;
        private static float _lastRosterChange = -999f;
        private static string _rosterRoom = "";
        private static string _tickRoom = "";
        private static float _lastScan = -999f;
        private static int _lastRosterCount = -1;

        /// <summary>Per-frame upkeep, driven from the always-on persistent tick so no
        /// join path can forget it.
        ///
        /// Note carefully what does NOT happen here: the periodic re-scan must not
        /// stamp the roster quarantine. Stamping it every tick would hold
        /// HonorBlock() at false forever and silently disable the entire feature —
        /// the quarantine exists to cover the window after a roster CHANGE, not to
        /// be re-armed continuously.</summary>
        internal static void Tick()
        {
            try
            {
                StageCapability("tick");

                if (!PhotonNetwork.InRoom || PhotonNetwork.OfflineMode)
                {
                    // Edge-triggered, not every menu frame.
                    if (_tickRoom != "") ResetForRoomExit();
                    _tickRoom = "";
                    _lastRosterCount = -1;
                    return;
                }

                string room = PhotonNetwork.CurrentRoom != null ? (PhotonNetwork.CurrentRoom.Name ?? "") : "";
                if (room != _tickRoom)
                {
                    // Room-to-room without passing through the menu (rare, but a
                    // rejoin can look like this) — same reset, same reason.
                    if (_tickRoom != "") ResetForRoomExit();
                    _tickRoom = room;
                    _lastRosterCount = RawNonSpectatorCount();   // census basis: see ScanRoster (r8 find 2)
                    NoteRosterChange("room-change");
                    return;
                }

                // v3: deferred ticks are filled on the first frame their replica
                // is live, not at the next one-second scan.
                FillPendingAll();

                if (Time.unscaledTime - _lastScan < 1f) return;
                _lastScan = Time.unscaledTime;

                V3Upkeep();

                int n = RawNonSpectatorCount();   // census basis: see ScanRoster (r8 find 2)
                if (n != _lastRosterCount)
                {
                    // Belt and braces: we also hook the room callbacks, but a
                    // missed callback must not leave us honouring block with an
                    // unpatched peer present.
                    _lastRosterCount = n;
                    NoteRosterChange("count-change");
                    return;
                }

                ScanRoster("periodic");
            }
            catch { }
        }

        /// <summary>Called from the room callbacks and the persistent tick. The
        /// incapable flag is STICKY for the room: a peer that appears briefly and
        /// leaves must not re-enable block honouring underneath a stream it already
        /// partially simulated.</summary>
        internal static void NoteRosterChange(string why)
        {
            try
            {
                string room = PhotonNetwork.InRoom && PhotonNetwork.CurrentRoom != null
                    ? (PhotonNetwork.CurrentRoom.Name ?? "") : "";
                if (room != _rosterRoom)
                {
                    _rosterRoom = room;
                    _sawIncapablePeer = false;   // new room, fresh judgement
                    _capCache.Clear();
                    _lastSeq.Clear();
                }
                _lastRosterChange = Time.unscaledTime;
                ScanRoster(why);
            }
            catch { }
        }

        // THE FILTER IS THE REPLICATED READ, NOT THE FIRST-SIGHT CACHE.
        //
        // Both helpers below feed ScanRoster, whose output is a fail-closed
        // capability REFUSAL: an actor in this list that does not advertise the
        // poison capability makes THIS seat sticky-incapable, arms the roster
        // quarantine, and stops it honouring blocks. Those are cross-seat
        // decisions — they only behave if every seat reaches the same one from
        // the same bytes — and RoomActors.IsSpectator cannot deliver that: it
        // writes its answer into _roleByActor at THIS seat's FIRST SIGHT of an
        // actor and never re-reads the property, so what it returns is a
        // function of when this seat happened to look. Two seats that first
        // touch an actor at different moments hold different rosters for the
        // whole room, and a rule computed from two rosters is two rules — which
        // reaches fighter damage through block honouring.
        //
        // These two sites were argued the other way one round ago, on the
        // reading that this roster GRANTS authority and the cache therefore
        // usefully holds "joined as a spectator" fixed. It does not grant: it
        // refuses. Where the replicated read is wrong it is wrong on every seat
        // at once and self-heals on the next call, and it errs toward counting an
        // actor as a FIGHTER, which is the fail-closed direction here (#276).
        private static int RawNonSpectatorCount()
        {
            try
            {
                var list = PhotonNetwork.PlayerList;
                if (list == null) return 0;
                int n = 0;
                for (int i = 0; i < list.Length; i++)
                    if (list[i] != null && !RoomActors.IsSpectatorReplicated(list[i])) n++;
                return n;
            }
            catch { return 0; }
        }

        /// <summary>Bug 472 r1: null (unreadable, fail closed) when the list
        /// is missing, holds a null entry, or throws; never a partial list.</summary>
        private static List<Photon.Realtime.Player> RawNonSpectators()
        {
            var keep = new List<Photon.Realtime.Player>(4);
            try
            {
                var list = PhotonNetwork.PlayerList;
                if (list == null) return null;
                for (int i = 0; i < list.Length; i++)
                {
                    if (list[i] == null) return null;
                    if (!RoomActors.IsSpectatorReplicated(list[i])) keep.Add(list[i]);
                }
            }
            catch { return null; }
            return keep;
        }

        private static void ScanRoster(string why)
        {
            try
            {
                if (!PhotonNetwork.InRoom || PhotonNetwork.OfflineMode) return;
                // Census basis (Aug 10 r8 find 2, the GrowSync Quorum rule):
                // raw PhotonNetwork.PlayerList filtered ONLY by the
                // replicated cr_spec role prop. RoomActors.ActiveFighters was
                // used here and REJECTED — its frozen-roster filter is LOCAL
                // state, and roster freezing is legally divergent between
                // seats, so an unmarked intruder was excluded on one seat and
                // included on the other: the sticky incapable flag (and with
                // it victim-side block honouring) then split across clients,
                // directly changing fighter damage. With the raw list every
                // seat counts the same actors from the same replicated data;
                // an unmarked intruder reads INCAPABLE on every seat
                // symmetrically — fail-closed, rule-symmetric — until the
                // master's close removes it. Declared spectators (cr_spec,
                // replicated) are excluded identically everywhere; the sticky
                // flag stays deliberately sticky.
                var list = RawNonSpectators();
                if (list == null || list.Count == 0) return;

                bool anyIncapable = false;
                var detail = new List<string>();
                foreach (var p in list)
                {
                    bool ok = false;
                    if (p != null && p.CustomProperties != null)
                    {
                        object v;
                        if (p.CustomProperties.TryGetValue(CapabilityProp, out v) && v is int)
                            ok = ((int)v) == CapabilityValue;
                    }
                    if (!ok) anyIncapable = true;
                    detail.Add((p != null ? p.ActorNumber : -1) + ":" + (ok ? "y" : "n"));
                }

                if (anyIncapable && !_sawIncapablePeer)
                {
                    _sawIncapablePeer = true;
                    // §7.1 (Codex mod-r1 F3): _rosterRoom stays raw for the
                    // room-change comparison above; only the LOG masks it on
                    // the broadcast seat — this line fires while SPECTATING
                    // whenever a watched fighter lacks the capability, and the
                    // room name is a join credential.
                    string roomForLog = BroadcastMode.IsBroadcastIdentity ? BroadcastMode.SafeRoomDesc() : _rosterRoom;
                    Plugin.Log.LogInfo("[POISON-CAP] room=" + roomForLog + " incapable peer present ("
                        + why + ") caps=" + string.Join(",", detail.ToArray()));
                }
            }
            catch { }
        }

        /// <summary>Would an INCAPABLE peer in this room be forcing ignoreBlock?
        ///
        /// Deliberately NOT VanillaFixSupport.GameplayScope(), even though that is
        /// the predicate PoisonGhostPatch itself uses. GameplayScope routes through
        /// CompetitiveRoomDetect.IsCompetitiveRoom(), whose ffa_ arm additionally
        /// requires FfaMode.EngineActive() — LOCAL state. Two victims in one room
        /// could then answer differently, which would make them honour block
        /// differently: not a health divergence (only the victim reads this), but a
        /// fairness inconsistency. The question here is purely about the ROOM'S
        /// IDENTITY, which every client reads identically, so test that directly.</summary>
        private static bool PeerWouldForceBypass()
        {
            try
            {
                if (!PhotonNetwork.InRoom || PhotonNetwork.CurrentRoom == null) return false;
                var props = PhotonNetwork.CurrentRoom.CustomProperties;
                if (props != null && props.ContainsKey("cr_ff")) return true;
                string n = PhotonNetwork.CurrentRoom.Name ?? "";
                return n.StartsWith("ranked_") || n.StartsWith("team_") || n.StartsWith("sct-")
                    || n.StartsWith("ovt_") || n.StartsWith("ffa_");
            }
            catch { return false; }
        }

        /// <summary>Victim-private. Consumed by nobody else — see the header note on
        /// why its conservative direction is free.</summary>
        private static bool HonorBlock()
        {
            try
            {
                if (Time.unscaledTime - _lastRosterChange < RosterQuarantineSeconds) return false;
                if (!_sawIncapablePeer) return true;         // everyone speaks the protocol
                return !PeerWouldForceBypass();             // private room: peer is block-aware
            }
            catch { return false; }
        }

        // ── Per-stream state ──────────────────────────────────────────────
        private static int _nextStream = 1;
        private static int _nextSeq = 1;
        private static bool _hooked;

        // Receiver-side high-water dedup, per SENDER. Same-sender reliable
        // channel-0 delivery is FIFO, so one int per sender replaces the old
        // unbounded HashSet + bit-packed key entirely.
        private static readonly Dictionary<int, int> _lastSeq = new Dictionary<int, int>();

        // Receiver-side stream records, keyed (viewId, streamId).
        private sealed class StreamRec
        {
            public Vector2 Slice;
            public Color Color;
            public int AttackerId;
            public bool Lethal;
            public byte DamageSource;
            public int Accepted;
            public int Blocked;
            public int Applied;
            // Creation order, for the spectator-seat eviction below.
            public int Seq;
            // v3 evidence: this seat owns the victim's view.
            public bool Own;
        }
        private static readonly Dictionary<long, StreamRec> _streams = new Dictionary<long, StreamRec>();

        // Spectator seats never prune records at Revive (the fence is deleted
        // — see ResetForView), so the table has room lifetime there. Bound it
        // (r2 find 4): past the cap, evict the OLDEST streams. A live stream
        // is never near the oldest at this size — poison/Decay streams run
        // seconds, the cap holds hundreds — so eviction only ever drops
        // long-completed records. Fighter seats prune at Revive and stay far
        // below the cap; the eviction simply never fires for them.
        private const int STREAM_RECORD_CAP = 512;
        private static int _recSeq;

        private static void EvictOldestStreams()
        {
            // Spectator seats ONLY (r3 find 2): a fighter seat evicting a
            // live stream would drop real damage ticks — and fighters prune
            // at Revive anyway, so the cap has no job there.
            if (!RoomActors.LocalIsSpectator) return;
            if (_streams.Count <= STREAM_RECORD_CAP) return;
            var keys = new List<long>(_streams.Keys);
            keys.Sort((a, b) => _streams[a].Seq.CompareTo(_streams[b].Seq));
            int drop = _streams.Count - (STREAM_RECORD_CAP * 3 / 4);
            for (int i = 0; i < drop && i < keys.Count; i++) _streams.Remove(keys[i]);
        }

        // Last time (server clock) we heard ANY verdict from this actor.
        private static readonly Dictionary<int, int> _lastHeardServerTs = new Dictionary<int, int>();

        // ── Late-verdict evidence (bugs 406/407, C1) ──────────────────────
        // EVIDENCE ONLY: nothing here applies, withholds or reorders damage.
        // When this seat's ShadowDot has reported [POISON-SILENT] for an
        // actor, the first verdict that actor's stream then delivers here is
        // logged once as [POISON-LATE] with the stream, the tick and how late
        // it came (server clock, from the shadow's arming and from the silence
        // report). A silence no verdict ever answered is logged once at the
        // point end. One record per actor, the earliest silence kept, so the
        // lines are bounded by the [POISON-SILENT] lines themselves.
        private struct SilenceRec { internal int ViewId, ArmedTs, ReportedTs; }
        // The point-end hook reads and clears this map (seat evidence fix pass 4,
        // F4): a CappedMap of LATE_CAP actors, so the reset is bounded by the cap;
        // a new actor at the cap is refused and counted (DrainLateSilences logs it).
        private static readonly SeatEvidenceCore.CappedMap<int, SilenceRec> _silence = new SeatEvidenceCore.CappedMap<int, SilenceRec>(LATE_CAP);

        private static void NoteSilence(int actor, int viewId, int armedTs)
        {
            try
            {
                if (_silence.ContainsKey(actor)) return;
                _silence.Set(actor, new SilenceRec { ViewId = viewId, ArmedTs = armedTs, ReportedTs = PhotonNetwork.ServerTimestamp });
            }
            catch { }
        }

        private static void NoteVerdictAfterSilence(int actor, int viewId, int streamId, int tick)
        {
            try
            {
                SilenceRec s;
                if (_silence.Count == 0 || !_silence.TryGetValue(actor, out s)) return;
                _silence.Remove(actor);
                int now = PhotonNetwork.ServerTimestamp;
                int fromArm, fromReport;
                unchecked { fromArm = now - s.ArmedTs; fromReport = now - s.ReportedTs; }
                Plugin.Log.LogInfo("[POISON-LATE] verdict after silence: view=" + viewId + " stream=" + streamId + " tick=" + tick
                    + " silent_view=" + s.ViewId + " delay_from_arm_ms=" + fromArm + " delay_from_silence_ms=" + fromReport);
            }
            catch { }
        }

        // Unanswered silences captured at a point end (F4): preallocated, the
        // line is written by DrainLateSilences on Plugin's tick.
        private const int LATE_CAP = 32;
        private static readonly int[] _lateView = new int[LATE_CAP], _lateFromArm = new int[LATE_CAP];
        private static int _lateCount, _lateDropped;

        /// <summary>Point end (inside the point-decided hook): every silence
        /// still unanswered is captured once, then forgotten (the revive that
        /// follows restarts every stream). Captures only.</summary>
        internal static void ReportUnansweredSilences()
        {
            try
            {
                if (_silence.Count == 0) return;
                int now = PhotonNetwork.ServerTimestamp;
                // hard-capped (seat evidence fix pass 2, F4): what does not fit is counted
                var e = _silence.GetEnumerator();
                int taken = 0;
                for (; _lateCount < LATE_CAP && e.MoveNext(); taken++)
                {
                    var kv = e.Current;
                    int fromArm; unchecked { fromArm = now - kv.Value.ArmedTs; }
                    _lateView[_lateCount] = kv.Value.ViewId; _lateFromArm[_lateCount] = fromArm; _lateCount++;
                }
                _lateDropped += _silence.Count - taken;
                _silence.Clear();
            }
            catch { }
        }

        /// <summary>From PointEvidence.Drain, on Plugin's tick.</summary>
        internal static void DrainLateSilences()
        {
            int n = _lateCount;
            _lateCount = 0;
            for (int i = 0; i < n; i++)
                Plugin.Log.LogInfo("[POISON-LATE] no verdict after silence by the point end: view=" + _lateView[i]
                    + " delay_from_arm_ms=" + _lateFromArm[i]);
            if (_lateDropped > 0)
            {
                int d = _lateDropped; _lateDropped = 0;
                Plugin.Log.LogWarning("[POISON-LATE] " + d + " unanswered silences not logged: every slot was waiting");
            }
            int refused = _silence.TakeRefused();
            if (refused > 0)
                Plugin.Log.LogWarning("[POISON-LATE] " + refused + " silence(s) not kept: " + LATE_CAP + " actors already held");
        }

        // Revive fence: verdicts whose stream began before the victim's most
        // recent revive are dropped. Defaults to "unset" so a late joiner drops
        // nothing — that absence is exactly the gap that made the old per-life
        // counter unusable.
        private static readonly Dictionary<int, int> _reviveServerTs = new Dictionary<int, int>();

        private static long StreamKey(int viewId, int streamId)
            => ((long)viewId << 32) ^ (uint)streamId;

        /// <summary>Quantise the stream total so the authority, every shadow and the
        /// audio loop all enumerate the SAME number of ticks. RayHitPoison passes
        /// `damage * transform.forward / count` and transform.forward can differ by
        /// an ULP between replicas — enough to flip the final
        /// `while (damageDealt &lt; damageToDeal)` iteration. One helper, so the three
        /// call sites cannot drift apart.</summary>
        internal static float Quantise(float magnitude)
            => Mathf.Round(magnitude * 1000f) / 1000f;

        /// <summary>PhotonNetwork.ServerTimestamp is an int of milliseconds and WRAPS
        /// roughly every 24.8 days. Every comparison must be unchecked subtraction —
        /// `a > b` is wrong across the wrap and would fence off every verdict for
        /// about as long as it takes someone to notice.</summary>
        private static bool ServerTsAfter(int a, int b) { unchecked { return (a - b) > 0; } }

        /// <summary>Sequence-number ordering. Same unchecked-subtraction shape as
        /// ServerTsAfter and for the same reason (a monotonic counter that would wrap
        /// at int.MaxValue), but kept as a separate name because a seq is not a
        /// timestamp and reading `ServerTsAfter(seq, last)` at the call site invited
        /// exactly that confusion.</summary>
        private static bool SeqAfter(int a, int b) { unchecked { return (a - b) > 0; } }

        internal static void ResetForView(int viewId)
        {
            try
            {
                // Aug 11 spectator fix (playtest item 2): a spectator's Revive
                // timeline is DECOUPLED from the victim's — our Move-tail
                // Revive runs LATE (downstream of the map-settle spin), while
                // the victim is still publishing the round's live stream.
                // Stamping "now" and deleting every record here silently
                // dropped that stream's whole tail (and the Revive itself had
                // just reset health to max), which is why poison/Decay never
                // moved health bars for spectators. On a spectator seat the
                // revive fence is DELETED outright — no stamp, no removal
                // (records clear on room exit). Codex r1 killed the tempting
                // middle grounds: fencing on OUR call-in receipt time races
                // streams a fighter starts inside our dispatch lag (their
                // start ts predates our receipt ts), and treating any local
                // Revive as the boundary preserves/deletes wrongly for
                // Phoenix (Revive(false)) and card-apply revives. With no
                // fence the worst case is bounded and tiny: a victim's
                // authority coroutine dies at its own death/revive, so the
                // only stale arrivals are ticks already in flight (~1-2
                // slices within one RTT) — a couple of HP briefly shaved off
                // a just-healed bar, versus whole live streams wrongly
                // killed. Display seat, display-sized error.
                if (RoomActors.LocalIsSpectator)
                {
                    // Eaten-verdict evidence: after bug 216, observer-local
                    // lifecycle bits are advisory and cannot create this gap.
                    // A future hit means component resolution or an exception
                    // still prevented the direct write. Cap keeps repeats cheap.
                    foreach (var kv in _streams)
                    {
                        if ((int)(kv.Key >> 32) != viewId) continue;
                        if (kv.Value.Accepted > kv.Value.Applied)
                            VanillaFixSupport.DiagLimited("spect-eaten",
                                "[POISON-SYNC] SPECT-EATEN v" + viewId + " accepted="
                                + kv.Value.Accepted + " applied=" + kv.Value.Applied, 20);
                    }
                    return;
                }
                _reviveServerTs[viewId] = PhotonNetwork.ServerTimestamp;
                var dead = new List<long>();
                foreach (var kv in _streams)
                    if ((int)(kv.Key >> 32) == viewId) dead.Add(kv.Key);
                foreach (var k in dead) _streams.Remove(k);
            }
            catch { }
        }

        /// <summary>Drop every scrap of per-room state. Actor numbers and ViewIDs are
        /// per-room and BOTH get recycled, so carrying any of this across a room
        /// boundary means attributing one person's capability, sequence numbers or
        /// liveness to a different person. Called on the room-EXIT edge — keying the
        /// reset on the room NAME is not enough, because ROUNDS room codes and
        /// mod-issued names can repeat.</summary>
        private static void ResetForRoomExit()
        {
            try
            {
                _capCache.Clear();
                _capRoom = "";
                ResetVerdict();   // bug 472: the next room's verdict is read afresh
                _lastSeq.Clear();
                _streams.Clear();
                _lastHeardServerTs.Clear();
                _silence.Clear();
                PointEvidence.ResetForRoomExit();
                _reviveServerTs.Clear();
                _sawIncapablePeer = false;
                _rosterRoom = "";
                _lastRosterChange = -999f;
                _recSeq = 0;
                // v3: every held record retires with its evidence line, then
                // all room state goes (actor numbers and view ids are per room).
                _ledger.Clear();
                DrainRetired();
                try { RetireOpenV3(-1, "room-exit"); } catch { }   // the room is gone: no one to send a catch-up or a tick to
                _openV3.Clear();
                _retainer.Clear();
                _todayKeys.Clear();
                _todayKeyCount = 0;
                _todaySaturated = false;
                try { _claims.FlushRate(NowMs(), true); DrainClaimLines(); } catch { }   // M2: no aggregate is lost at exit
                _claims.Clear();
                _act.Clear();
                _epochBroken = false;
                _v3Log.Reset();
                _lastActivateSent = -999f;
                _v3LastRoomEvent = -999f;
                _v3RetakeDue = false;
                _inbox.Clear();
                _hitStack.Clear();
                _skipLines = 0;
                _prefixFaults = 0;
                _refusedLines = 0;
            }
            catch { }
        }

        // ── Convergence v3 (bugs 406/407): the shell around PoisonLedgerCore ──
        //
        // Every decision is made in PoisonLedgerCore.cs (pure; executed by
        // tools/tests/poison-ledger). This section feeds it what the game and
        // the network say and carries out what it returns. Record:
        // POISON-CONVERGENCE-AMENDMENTS-V3.md (local notes).
        //
        //  Every v3-only message is ADDRESSED (TargetActors), never sent to a
        //  receiver group, so an actor this seat has not seen join is never an
        //  addressee. The stream header and ticks stay today's bytes to all.
        //  TYPE 2 claim:    2, PROTO, victimViewId, projViewId, claimId, hitTs,
        //                   nPoison(byte), epochTs, epochSet   (9, to the victim's owner, acknowledged)
        //  TYPE 3 summary:  3, PROTO, viewId, streamId, epochTs, epochSet,
        //                   sliceX, sliceY, colR, colG, colB, attackerPlayerId,
        //                   lethal, damageSource, ticks, committed(byte[]),
        //                   blocked(byte[]), seq               (18, to the stream's holders: its LIFE
        //                                                       addressees and the actors it was replayed to)
        //  TYPE 4 activate: 4, PROTO, aid, fighters(int[]), pointTs, pointSet
        //                                                      (6, master to present cr_pois3 actors)
        //  TYPE 5 ack:      5, PROTO, aid, masterActor         (4, to present cr_pois3 actors)
        //  TYPE 6 life:     6, PROTO, viewId, streamId, epochTs, epochSet
        //                                                      (6, to acknowledged actors, just
        //                                                       before that stream's header)
        // The released build (v1.40.3, PoisonSync.cs:837 and :844-846) drops
        // every one of these silently before any indexed read; addressing
        // keeps them off it anyway.
        private const byte TypeClaim = V3Wire.TypeClaim;
        private const byte TypeSummary = V3Wire.TypeSummary;
        private const byte TypeActivate = V3Wire.TypeActivate;
        private const byte TypeAck = V3Wire.TypeAck;
        private const byte TypeLife = V3Wire.TypeLife;

        private static readonly PoisonLedgerCore _ledger = new PoisonLedgerCore();
        private static readonly ClaimCore _claims = new ClaimCore();
        private static readonly ActivationCore _act = new ActivationCore();
        private static readonly EpochInbox _inbox = new EpochInbox();
        private static readonly PointRetainer _retainer = new PointRetainer();
        private static readonly LedgerApplier _applier = new LedgerApplier();

        // A boundary RPC seen without its send stamp leaves this seat unable to
        // name lives the way the others do: every record it holds for the
        // views that boundary ends retires at once (V4 B4), and for the rest of
        // the room it stamps no LIFE message, sends and accepts no claim, sends
        // no replay, ignores summaries and handles every header by today's path.
        private static bool _epochBroken;
        // Night 2026-10-19: the v3 line budget is per point (V3LineLog), no
        // longer 24 per room.
        private static readonly V3LineLog _v3Log = new V3LineLog();
        private static int _activateSeq;
        private static float _lastActivateSent = -999f;
        private static float _v3LastRoomEvent = -999f;
        private static bool _v3RetakeDue;

        private static long NowMs() { return (long)(Time.realtimeSinceStartup * 1000f); }

        private static int LocalActor()
        {
            try { return PhotonNetwork.LocalPlayer != null ? PhotonNetwork.LocalPlayer.ActorNumber : -1; }
            catch { return -1; }
        }

        /// <summary>Bounded v3 state lines (per point, V3LineLog).</summary>
        private static void V3Line(string text)
        {
            string line = _v3Log.Note(text);
            if (line != null) Plugin.Log.LogInfo("[POISON-LEDGER] " + line);
        }

        private static int[] PresentActors()
        {
            var keep = new List<int>(4);
            try
            {
                var list = PhotonNetwork.PlayerList;
                if (list != null)
                    for (int i = 0; i < list.Length; i++)
                        if (list[i] != null) keep.Add(list[i].ActorNumber);
            }
            catch { }
            return keep.ToArray();
        }

        /// <summary>The players the game is scoring (RoomActors.ActiveFighters:
        /// spectators and unkept actors excluded), as actor numbers.</summary>
        private static int[] Fighters()
        {
            var keep = new List<int>(4);
            try
            {
                var f = RoomActors.ActiveFighters();
                if (f != null)
                    for (int i = 0; i < f.Length; i++)
                        if (f[i] != null) keep.Add(f[i].ActorNumber);
            }
            catch { }
            return keep.ToArray();
        }

        /// <summary>Raw replicated read of cr_pois3 on a present actor
        /// (spectators included): integer 1 or not capable.</summary>
        private static bool HasCap3(int actor)
        {
            try
            {
                var list = PhotonNetwork.PlayerList;
                if (list == null) return false;
                for (int i = 0; i < list.Length; i++)
                {
                    var p = list[i];
                    if (p == null || p.ActorNumber != actor) continue;
                    object v;
                    return p.CustomProperties != null && p.CustomProperties.TryGetValue(CapabilityPropV3, out v)
                        && v is int && (int)v == CapabilityValue;
                }
            }
            catch { }
            return false;
        }

        /// <summary>THE v3 GATE (amendments A2b, V4 B1), re-read at every
        /// decision: a LIFE message, a claim send, a claim accept. On only while
        /// this seat holds the current master's activation over exactly the
        /// fighters it sees, bound to this seat's point epoch, every fighter
        /// carries cr_pois3=1 and has acknowledged it, and no join, leave or
        /// cr_pois3 change has been observed since. The next point boundary
        /// kills it here. Rooms stay open; spectators neither block nor are
        /// required.</summary>
        internal static bool V3On(out string why)
        {
            why = "unknown";
            try
            {
                if (!V3PatchesLive) { why = "patches"; return false; }
                if (Plugin.modDisabled) { why = "mod-disabled"; return false; }
                if (!RoomVerdictOn()) { why = "room-verdict"; return false; }   // bug 472
                if (_epochBroken) { why = "epoch-broken"; return false; }
                if (!PhotonNetwork.InRoom || PhotonNetwork.OfflineMode || PhotonNetwork.CurrentRoom == null)
                { why = "no-room"; return false; }
                return _act.Evaluate(Fighters(), HasCap3, NowMs(), _ledger.PointEpoch, out why);
            }
            catch (Exception ex) { why = "error:" + ex.GetType().Name; return false; }
        }

        /// <summary>Photon room callbacks (Plugin.OnPlayerEnteredRoom,
        /// OnPlayerLeftRoom): every entry or departure, spectators included,
        /// turns v3 off on this seat until a fresh acknowledged activation.</summary>
        internal static void V3RoomEvent(string kind, Photon.Realtime.Player p)
        {
            try
            {
                string why = kind + " actor=" + ClaimLine.N(p != null ? p.ActorNumber : -1);
                bool was = _act.Live;
                _act.OnRoomEvent(why);
                _v3LastRoomEvent = Time.unscaledTime;
                if (was) V3Line("v3 off why=" + why + " (a fresh activation is needed)");
            }
            catch { }
        }

        /// <summary>Plugin.OnPlayerPropertiesUpdate: a cr_pois3 change on any
        /// actor is a room event for v3.</summary>
        internal static void V3PropsChanged(Photon.Realtime.Player target, ExitGames.Client.Photon.Hashtable changed)
        {
            try
            {
                if (changed != null && changed.ContainsKey(CapabilityPropV3)) V3RoomEvent("cap-change", target);
            }
            catch { }
        }

        /// <summary>Once a second: the state line and the master's activation
        /// offer, bound to its point epoch. A point boundary kills the
        /// activation on every seat (V3On); the master then offers over the new
        /// point without waiting out the 10 s spacing.</summary>
        private static void V3Upkeep()
        {
            try
            {
                // M2: every sender's claims-past-the-rate aggregate whose second
                // has ended is written now, so none waits on that sender's next claim.
                try { _claims.FlushRate(NowMs(), false); DrainClaimLines(); } catch { }
                LifeEpoch evidenceBefore = default(LifeEpoch), evidenceActivation = default(LifeEpoch);
                bool evidenceLive = false, evidenceReady = false;
                try
                {
                    evidenceBefore = _ledger.PointEpoch;
                    evidenceActivation = _act.Epoch;
                    evidenceLive = _act.Live;
                    evidenceReady = true;
                }
                catch { }
                string why;
                bool on = V3On(out why);
                try
                {
                    if (evidenceReady)
                    {
                        string upkeepBoundaryLine = _v3Log.OnPoint(evidenceBefore, _ledger.PointEpoch, evidenceActivation, evidenceLive);
                        if (upkeepBoundaryLine != null) Plugin.Log.LogInfo("[POISON-LEDGER] " + upkeepBoundaryLine);
                    }
                }
                catch { }
                try
                {
                    string state = on ? "v3 " + why : "v3 off why=" + why;
                    string stateLine = _v3Log.State(state);
                    if (stateLine != null) Plugin.Log.LogInfo("[POISON-LEDGER] " + stateLine);
                }
                catch { }

                if (!PhotonNetwork.IsMasterClient || _epochBroken || !V3PatchesLive || !RoomVerdictOn()) return;   // bug 472
                if (_act.Live && !_v3RetakeDue) return;
                bool settled = Time.unscaledTime - _v3LastRoomEvent >= RosterQuarantineSeconds
                    && Time.unscaledTime - _lastRosterChange >= RosterQuarantineSeconds;
                int[] fighters = Fighters();
                if (!V3Targets.ShouldOffer(fighters, HasCap3, settled)) return;
                if (!_v3RetakeDue && Time.unscaledTime - _lastActivateSent < 10f) return;
                _v3RetakeDue = false;
                _lastActivateSent = Time.unscaledTime;
                int aid = ++_activateSeq;
                int[] to = V3Targets.Capable(PresentActors(), HasCap3);
                LifeEpoch point = _ledger.PointEpoch;
                bool ok = RaiseTo(V3Wire.Activate(aid, fighters, point), to);
                V3Line("activation " + (ok ? "sent" : "send-failed") + " a=" + aid + " fighters=" + fighters.Length
                    + " point=" + point + " addressees=" + to.Length);
            }
            catch { }
        }

        /// <summary>Every v3-only send: addressed to the named actors only.</summary>
        private static bool RaiseTo(object[] payload, int[] targets)
        {
            try
            {
                if (targets == null || targets.Length == 0) return false;
                var o = new RaiseEventOptions { TargetActors = targets };
                return PhotonNetwork.RaiseEvent(EventCode, payload, o, SendOptions.SendReliable);
            }
            catch (Exception ex)
            {
                if (!ClaimStartFault("raise", ex))   // fix pass 4: inside a claim's start, its line counts it
                    Plugin.Log.LogWarning("[POISON-AUTH] raise threw: " + ex.Message);
                return false;
            }
        }

        private static void OnActivate(int sender, object[] a)
        {
            try
            {
                if (a.Length < 6 || !(a[2] is int) || !(a[3] is int[]) || !(a[4] is int) || !(a[5] is bool)) return;
                int aid = (int)a[2];
                var fighters = (int[])a[3];
                var point = (bool)a[5] ? LifeEpoch.At((int)a[4]) : default(LifeEpoch);
                int master = PhotonNetwork.MasterClient != null ? PhotonNetwork.MasterClient.ActorNumber : -1;
                LifeEpoch evidenceBefore = default(LifeEpoch), evidenceActivation = default(LifeEpoch);
                bool evidenceLive = false, evidenceReady = false;
                try
                {
                    evidenceBefore = _ledger.PointEpoch;
                    evidenceActivation = _act.Epoch;
                    evidenceLive = _act.Live;
                    evidenceReady = true;
                }
                catch { }
                if (!_act.OnActivate(sender, master, aid, fighters, point, NowMs()))
                {
                    V3Line("activation ignored a=" + aid + " from=" + sender + " (not the master)");
                    return;
                }
                // V4 B1: a seat holding no boundary, or an older one, takes the
                // master's point epoch (the send stamp that boundary RPC carries
                // on every seat); a seat holding a newer one does not acknowledge.
                if (point.Set) _ledger.AdoptPoint(point.Ts);
                try
                {
                    if (evidenceReady)
                    {
                        string activationBoundaryLine = _v3Log.OnPoint(evidenceBefore, _ledger.PointEpoch, evidenceActivation, evidenceLive);
                        if (activationBoundaryLine != null) Plugin.Log.LogInfo("[POISON-LEDGER] " + activationBoundaryLine);
                    }
                }
                catch { }
                bool ack = !_epochBroken && V3PatchesLive && RoomVerdictOn() && _act.ShouldAck(Fighters(), HasCap3, _ledger.PointEpoch);
                bool sent = ack && RaiseTo(V3Wire.Ack(aid, sender), V3Targets.Capable(PresentActors(), HasCap3));
                if (sent) _act.NoteSelfAck();
                V3Line("activation received a=" + aid + " from=" + sender + " fighters=" + fighters.Length
                    + " point=" + point + " ack=" + (ack ? (sent ? "sent" : "send-failed") : "refused"));
            }
            catch { }
        }

        private static void OnAck(int sender, object[] a)
        {
            try
            {
                if (a.Length < 4 || !(a[2] is int) || !(a[3] is int)) return;
                // V4 B3: the first acknowledgement of this activation from an
                // actor gets the replay of this seat's retained streams.
                if (_act.OnAck(sender, (int)a[3], (int)a[2])) ReplayTo(sender);
            }
            catch { }
        }

        /// <summary>A LIFE message: only the view's owner names its stream's life.</summary>
        private static void OnLife(int sender, object[] a)
        {
            try
            {
                if (a.Length < 6 || !(a[2] is int) || !(a[3] is int) || !(a[4] is int) || !(a[5] is bool)) return;
                var view = PhotonView.Find((int)a[2]);
                if (view == null || view.Owner == null || view.Owner.ActorNumber != sender) return;
                _inbox.Note((int)a[2], (int)a[3], (bool)a[5] ? LifeEpoch.At((int)a[4]) : default(LifeEpoch));
            }
            catch { }
        }

        /// <summary>V4 B1: this seat creates a NEW v3 record (from a LIFE-led
        /// header or a summary) only after acknowledging an activation bound to
        /// its current point epoch, for a life in that point, and never after
        /// a boundary without its stamp.</summary>
        private static bool AcceptNewV3(LifeEpoch life)
        {
            if (_epochBroken) return false;
            LifeEpoch point = _ledger.PointEpoch;
            return _act.AcceptsAt(point) && _ledger.InPoint(life);
        }

        // V4 B3: every stream this seat took by today's path, per view, until
        // that view's next revive here. A summary for such a stream is refused,
        // so no catch-up ever lands on top of today's path. Past TodayKeyCap
        // keys the seat stops recording and refuses every summary for a stream
        // it does not already hold, for the rest of the room.
        private const int TodayKeyCap = 8192;
        private static readonly Dictionary<int, HashSet<int>> _todayKeys = new Dictionary<int, HashSet<int>>();
        private static int _todayKeyCount;
        private static bool _todaySaturated;

        private static void NoteTodayPath(int view, int stream)
        {
            HashSet<int> set;
            if (_todayKeys.TryGetValue(view, out set) && set.Contains(stream)) return;
            if (_todayKeyCount >= TodayKeyCap) { _todaySaturated = true; return; }
            if (set == null) { set = new HashSet<int>(); _todayKeys[view] = set; }
            set.Add(stream);
            _todayKeyCount++;
        }

        private static bool TodayPathHeld(int view, int stream)
        {
            if (_todaySaturated) return true;
            HashSet<int> set;
            return _todayKeys.TryGetValue(view, out set) && set.Contains(stream);
        }

        private static void ForgetTodayPath(int view)
        {
            HashSet<int> set;
            if (!_todayKeys.TryGetValue(view, out set)) return;
            _todayKeyCount -= set.Count;
            _todayKeys.Remove(view);
        }

        /// <summary>The ledger's view of "this replica can take a tick now":
        /// the gates that silently eat a DoDamage call (HealthHandler.cs:269)
        /// and, on a fighter seat, EndScreenKill's refusal window.</summary>
        private static bool LiveReplica(PhotonView view)
        {
            try
            {
                if (view == null) return false;
                var cd = view.GetComponent<CharacterData>();
                var hh = view.GetComponent<HealthHandler>();
                if (cd == null || hh == null) return false;
                if (!cd.isPlaying || cd.dead || hh.isRespawning) return false;
                if (!RoomActors.LocalIsSpectator && EndScreenKillPatch.RefusesNow()) return false;
                return true;
            }
            catch { return false; }
        }

        /// <summary>Header data from a TYPE 0 (offset 5) or TYPE 3 (offset 6).</summary>
        private static StreamRec RecFrom(object[] a, int o, bool own)
        {
            return new StreamRec
            {
                Slice = new Vector2((float)a[o], (float)a[o + 1]),
                Color = new Color((float)a[o + 2], (float)a[o + 3], (float)a[o + 4], 1f),
                AttackerId = (int)a[o + 5],
                Lethal = (bool)a[o + 6],
                DamageSource = (byte)a[o + 7],
                Seq = ++_recSeq,
                Own = own,
            };
        }

        private static void OnSummaryV3(PhotonView view, object[] a, int viewId, int streamId)
        {
            if (_epochBroken) return;
            if (_streams.ContainsKey(StreamKey(viewId, streamId))) return;   // today's path owns it here
            if (!(a[4] is int) || !(a[5] is bool) || !(a[14] is int)) return;
            var epoch = (bool)a[5] ? LifeEpoch.At((int)a[4]) : default(LifeEpoch);
            // V4 B1/B3: a summary creates a record only under an acknowledged
            // activation of this seat's point, for a life in that point, and
            // never for a stream this seat took by today's path.
            if (_ledger.Find(viewId, streamId) == null
                && (TodayPathHeld(viewId, streamId) || !AcceptNewV3(epoch))) return;
            var held = _ledger.OnSummary(viewId, streamId, epoch, (int)a[14], a[15] as byte[], a[16] as byte[],
                RecFrom(a, 6, view.IsMine), LiveReplica(view), _applier);
            if (held == null) LedgerRefused(viewId, streamId);
            DrainRetired();
        }

        /// <summary>The header data a v3 stream's summary carries.</summary>
        private sealed class SummaryData
        {
            internal float SliceX, SliceY, R, G, B;
            internal int AttackerId, DamageSource;
            internal bool Lethal;
        }

        /// <summary>The open v3 streams this seat is the authority for, from
        /// the header until the close summary. Each is also kept by _retainer
        /// (V4 B3) and replayed to late acknowledgers while its life and point
        /// are the view's current ones. A stream leaves here at its close, or
        /// retired (StreamSend.Retire: a failed header, a fence this seat could
        /// not record, room exit), after which nothing more is sent for it.</summary>
        private static readonly Dictionary<long, StreamSend> _openV3 = new Dictionary<long, StreamSend>();

        /// <summary>One summary of a kept stream, as it stands now, to the
        /// given actors. False when nothing was sent.</summary>
        private static bool SendSummary(Kept k, int[] to)
        {
            var d = k.Payload as SummaryData;
            if (d == null || to == null || to.Length == 0) return false;
            int ticks = k.Ticks;
            return RaiseTo(V3Wire.Summary(k.View, k.Stream, k.Life, d.SliceX, d.SliceY, d.R, d.G, d.B, d.AttackerId,
                d.Lethal, (byte)d.DamageSource, ticks, PoisonLedgerCore.Mask(k.Committed, ticks),
                PoisonLedgerCore.Mask(k.Blocked, ticks), _nextSeq++), to);
        }

        /// <summary>Sends the stream's close summary once, to its holders still
        /// present (never this seat), and keeps the stream for replay. Called
        /// at every exit of AuthoritativeDot and, for a coroutine stopped by
        /// dot.StopAllCoroutines() (RPCA_Die, RPCA_Die_Phoenix, Revive), by
        /// FlushOpenV3 from those methods' postfixes.</summary>
        private static void CloseV3(long key)
        {
            try
            {
                StreamSend s;
                if (!_openV3.TryGetValue(key, out s)) return;
                _openV3.Remove(key);
                Kept k = s.Kept;
                if (k == null || s.Retired) return;
                int[] to = PointRetainer.CloseTargets(k, PresentActors(), LocalActor());
                if (to.Length == 0) return;
                if (!SendSummary(k, to))
                    Plugin.Log.LogWarning("[POISON-AUTH] SUMMARY SEND FAILED v" + k.View + "/s" + k.Stream
                        + " — no catch-up for seats that missed this stream");
            }
            catch { }
        }

        /// <summary>V4 B3: an actor acknowledged this seat's activation for the
        /// first time. It gets, once, a summary of every stream of this seat's
        /// own views in their CURRENT life and this point that it neither holds
        /// nor handled by today's path, and is a holder of each from then on. A
        /// stream whose send failed leaves it a non-holder, so its
        /// acknowledgement of a later activation in this point retries it.</summary>
        private static void ReplayTo(int actor)
        {
            try
            {
                int self = LocalActor();
                if (_epochBroken || actor == self) return;
                LifeEpoch point = _ledger.PointEpoch;
                if (!_act.BoundTo(point)) return;
                int sent = 0, failed = 0;
                foreach (int view in _retainer.Views())
                {
                    LifeEpoch life;
                    if (!_ledger.FenceOf(view, out life)) continue;
                    foreach (var k in _retainer.ReplayFor(actor, self, view, point, life))
                    {
                        if (SendSummary(k, new[] { actor })) sent++;
                        else { PointRetainer.Unmark(k, actor); failed++; }
                    }
                }
                if (sent + failed > 0)
                    V3Line("replay to=" + actor + " point=" + point + " sent=" + sent + " failed=" + failed);
            }
            catch { }
        }

        /// <summary>The view's DamageOverTime coroutines were just stopped:
        /// close every open v3 stream of that view.</summary>
        internal static void FlushOpenV3(int viewId)
        {
            try
            {
                if (_openV3.Count == 0) return;
                var keys = new List<long>();
                foreach (var kv in _openV3) if (kv.Value.View == viewId) keys.Add(kv.Key);
                foreach (long k in keys) CloseV3(k);
            }
            catch { }
        }

        /// <summary>Fix pass 2 (H2 and the send sweep): this seat's open v3
        /// streams of the view (every view when view &lt; 0) are retired -- out
        /// of the retained state, no summary, no replay -- and their coroutines
        /// send no later tick (AuthoritativeDot reads StreamSend.MaySendTick):
        /// once this seat has retired its own record of a stream, it raises
        /// nothing more for that stream.</summary>
        private static void RetireOpenV3(int view, string why)
        {
            if (_openV3.Count == 0) return;
            var keys = new List<long>();
            foreach (var kv in _openV3) if (view < 0 || kv.Value.View == view) keys.Add(kv.Key);
            foreach (long k in keys)
            {
                _openV3[k].Retire(_retainer, why);
                _openV3.Remove(k);
            }
        }

        private static int _refusedLines;
        private static void LedgerRefused(int viewId, int streamId)
        {
            if (_refusedLines >= 10) return;
            _refusedLines++;
            Plugin.Log.LogWarning("[POISON-LEDGER] v" + viewId + "/s" + streamId
                + " refused: this seat already holds the per-view ceiling of open records");
        }

        /// <summary>One evidence line per v3 record, at its retirement.</summary>
        private static void DrainRetired()
        {
            try
            {
                var log = _ledger.RetiredLog;
                if (log.Count == 0) return;
                bool spect = false;
                try { spect = RoomActors.LocalIsSpectator; } catch { }
                foreach (var r in log)
                {
                    var p = r.Payload as StreamRec;
                    Plugin.Log.LogInfo("[POISON-LEDGER] v" + r.View + "/s" + r.Stream
                        + " epoch=" + r.Life
                        + " own=" + (p != null && p.Own ? 1 : 0)
                        + " spectator=" + (spect ? 1 : 0)
                        + " cls0=" + ClassLetter(r.Cls0)
                        + " committed=" + r.Committed.Count
                        + " blocked=" + r.Blocked.Count
                        + " applied=" + r.Applied.Count
                        + " filled=" + r.Filled
                        + " catchup=" + r.CatchUp
                        + " pending_dropped=" + r.PendingDropped
                        + " after_signal=" + r.AfterSignal
                        + " summary=" + (r.SummarySeen ? 1 : 0)
                        + " dups=" + r.Duplicates
                        + " exceptions=" + r.Exceptions
                        + " retired=" + r.Retired);
                }
                log.Clear();
            }
            catch { }
        }

        private static string ClassLetter(LifeClass c)
        {
            return c == LifeClass.Current ? "C" : c == LifeClass.Next ? "N" : c == LifeClass.Ending ? "E" : "S";
        }

        /// <summary>Per frame: corrective application of deferred ticks for
        /// every view whose replica is live again.</summary>
        private static void FillPendingAll()
        {
            try
            {
                if (_ledger.Count == 0) return;
                foreach (int v in _ledger.ViewsWithPending())
                {
                    var view = PhotonView.Find(v);
                    if (view == null) continue;
                    _ledger.Fill(v, LiveReplica(view), _applier);
                }
                DrainRetired();
            }
            catch { }
        }

        /// <summary>The revive fence (HealthHandler.Revive's postfix). H2: a
        /// fault while recording it retires every v3 record of the view now
        /// (PoisonLedgerCore.Fence, then EpochBroken), before any tick of the
        /// next life can move health.</summary>
        internal static void OnLocalRevive(int viewId)
        {
            bool recorded = false;
            try { recorded = _ledger.Fence(viewId, () => { _ledger.OnRevive(viewId); return true; }); } catch { }
            if (!recorded) EpochBroken("revive fence not recorded: fault", viewId);
            try { DrainRetired(); } catch { }
            try { ForgetTodayPath(viewId); } catch { }
        }

        /// <summary>V4 B4 and fix pass 2 (H2): a fence this seat could not
        /// record -- a boundary without its stamp, a fault while recording one,
        /// or a boundary or revive method that threw. Every record held for
        /// the views it ends (view &lt; 0: every view) retires now, pending ticks
        /// dropped; this seat's own open v3 streams of those views are retired
        /// (nothing more is sent for them); and no v3 record is created again
        /// in this room.</summary>
        private static void EpochBroken(string why, int view)
        {
            try { RetireOpenV3(view, "epoch-broken"); } catch { }
            try { _ledger.Break(view); _inbox.Clear(); DrainRetired(); } catch { }
            if (_epochBroken) return;
            _epochBroken = true;
            V3Line("epoch-broken for this room: " + why + " (held records retired; today's rules from here)");
        }

        /// <summary>A hook's finalizer saw its method throw, so the fence that
        /// method carries may not have been recorded (H2): EpochBroken for the
        /// view (every view when the view cannot be read).</summary>
        internal static void FenceNotRecorded(string why, HealthHandler hh)
        {
            int view = -1;
            try { var v = hh != null ? hh.GetComponent<PhotonView>() : null; if (v != null) view = v.ViewID; } catch { view = -1; }
            EpochBroken(why, view);
        }

        /// <summary>The same for a fence that names every view (the point boundary).</summary>
        internal static void FenceNotRecorded(string why)
        {
            EpochBroken(why, -1);
        }

        /// <summary>The master's point-over, stamped with PUN's own send stamp
        /// for that RPC (one value on every seat). H2: the fence is recorded
        /// through PoisonLedgerCore.Fence, so a missing stamp or a fault while
        /// recording it retires every held v3 record now.</summary>
        internal static void NotePointBoundary(GM_ArmsRace gm)
        {
            bool inRoom = true;   // a fault reading the room state still records (or breaks): fail closed
            try { inRoom = PhotonNetwork.InRoom && !PhotonNetwork.OfflineMode; } catch { }
            if (!inRoom) return;
            // bug 472: the verdict this boundary's sender sent ahead of it (-1 when unknown, which applies 0)
            int boundarySender = -1;
            try { if (gm != null && gm.view != null) PoisonRpcStampPatch.TrySenderFor(gm.view.ViewID, out boundarySender); }
            catch { boundarySender = -1; }
            ApplyAtBoundary(boundarySender);
            int ts = 0;
            bool stamped = false;
            bool recorded = false;
            LifeEpoch evidenceBefore = default(LifeEpoch), evidenceActivation = default(LifeEpoch);
            bool evidenceLive = false, evidenceReady = false;
            try
            {
                evidenceBefore = _ledger.PointEpoch;
                evidenceActivation = _act.Epoch;
                evidenceLive = _act.Live;
                evidenceReady = true;
            }
            catch { }
            try
            {
                recorded = _ledger.Fence(-1, () =>
                {
                    stamped = gm != null && gm.view != null && PoisonRpcStampPatch.TryFor(gm.view.ViewID, out ts);
                    if (stamped) _ledger.NotePointBoundary(ts);
                    return stamped;
                });
            }
            catch { }
            try
            {
                if (evidenceReady)
                {
                    string pointBoundaryLine = _v3Log.OnPoint(evidenceBefore, _ledger.PointEpoch, evidenceActivation, evidenceLive);
                    if (pointBoundaryLine != null) Plugin.Log.LogInfo("[POISON-LEDGER] " + pointBoundaryLine);
                }
            }
            catch { }
            if (!recorded)
            {
                if (!stamped) EpochBroken("point-over without its RPC stamp", -1);
                else EpochBroken("point-over fence not recorded: fault", -1);
                return;
            }
            // Every seat's activation, bound to the previous point, is
            // dead from here (V3On); the master offers over this one at
            // its next scan, without the 10 s spacing.
            try { if (PhotonNetwork.IsMasterClient) _v3RetakeDue = true; } catch { }
        }

        /// <summary>A Phoenix death of the view: its boundary, recorded through
        /// PoisonLedgerCore.Fence (a missing stamp or a fault retires the view's
        /// held v3 records, every view's when the view cannot be read).</summary>
        internal static void NotePhoenixBoundary(HealthHandler hh)
        {
            bool inRoom = true;
            try { inRoom = PhotonNetwork.InRoom && !PhotonNetwork.OfflineMode; } catch { }
            if (!inRoom) return;
            PhotonView v = null;
            bool looked = false, recorded = false;
            try
            {
                v = hh != null ? hh.GetComponent<PhotonView>() : null;
                looked = true;
                int vid = v != null ? v.ViewID : -1;
                recorded = _ledger.Fence(vid, () =>
                {
                    int ts;
                    if (v == null || !PoisonRpcStampPatch.TryFor(v.ViewID, out ts)) return false;
                    _ledger.NotePhoenixBoundary(v.ViewID, ts);
                    return true;
                });
            }
            catch { }
            if (recorded) return;
            if (!looked) EpochBroken("Phoenix fence not recorded: view lookup fault", -1);
            else EpochBroken("Phoenix without its RPC stamp", v != null ? v.ViewID : -1);
        }

        /// <summary>The ledger's two ways to move health. Regular is today's
        /// application; Corrective is the funnel.</summary>
        private sealed class LedgerApplier : ILedgerApplier
        {
            public void Regular(PoisonLedgerCore.Rec r, int tick)
            {
                var view = PhotonView.Find(r.View);
                var rec = r.Payload as StreamRec;
                if (view == null || rec == null) return;
                rec.Accepted++;
                ApplyCommitted(view, rec, r.View, r.Stream, tick, true);
            }

            public void Corrective(PoisonLedgerCore.Rec r, int tick)
            {
                var view = PhotonView.Find(r.View);
                var rec = r.Payload as StreamRec;
                if (view == null || rec == null) return;
                ApplyCorrective(view, rec);
            }
        }

        private static Player FindPlayer(int playerId)
        {
            try
            {
                if (playerId >= 0 && PlayerManager.instance != null)
                    foreach (var p in PlayerManager.instance.players)
                        if (p != null && p.PlayerID == playerId) return p;
            }
            catch { }
            return null;
        }

        /// <summary>THE CORRECTION FUNNEL (amendment A3), the only way a late
        /// tick moves health, on fighter and spectator seats alike. It lowers
        /// this replica's health by the slice, never below min(health, 1), and
        /// arms the victim's own health-bar segment and its local damage number
        /// (v1.41.0 item 21, display only). It does not call DoDamage,
        /// so no DealtDamage chain runs (no lifesteal, refresh or card effect
        /// that spawns objects or deals more damage), no WasDealtDamage, no
        /// StopAllCoroutines and no RPC; it cannot raise a death and cannot
        /// raise health. A tick DamageRulesGate refuses is consumed.</summary>
        private static void ApplyCorrective(PhotonView view, StreamRec rec)
        {
            var cd = view.GetComponent<CharacterData>();
            var hh = view.GetComponent<HealthHandler>();
            if (cd == null || hh == null) return;
            if (DamageRulesGate.Refuses(hh, FindPlayer(rec.AttackerId))) return;
            float pre = cd.health;
            float floor = pre < 1f ? pre : 1f;
            float nh = pre - rec.Slice.magnitude;
            cd.health = nh < floor ? floor : nh;
            if (cd.health < pre)
            {
                rec.Applied++;
                // v1.41.0 item 21: the damage number for the health this
                // correction lowered, display only, through the same bridge
                // as the committed tick. Health before and after the write
                // above, so the number is the APPLIED drop (the floor already
                // taken), on fighter and spectator seats alike: this funnel
                // never calls DoDamage, so W1 cannot see it. Its own try,
                // ahead of the bar companion and apart from it (build R2 HC):
                // the bar is optional display, and a throw in it must not
                // cost a drop that is already committed its number.
                try
                {
                    DamageNumbers.NoteDirectDrop(view, pre, cd.health);
                }
                catch { }
                // The victim's own health-bar segment, display only, in its
                // own guard: a throw here reaches neither the number above
                // nor the caller.
                try
                {
                    var bar = view.GetComponentInChildren<HealthBar>(true);
                    if (bar != null) bar.TakeDamage(default, false);
                }
                catch { }
            }
        }

        // ── The start claim (amendments A5, A6, A8, A9) ──────────────────

        /// <summary>One ProjectileHit.Hit call on this seat: whether it runs the
        /// hit locally without broadcasting it (the drill window,
        /// ProjectileHit.cs:187 reads sendCollisions), and which victims it
        /// has already armed a claim for.</summary>
        private sealed class HitFrame
        {
            internal ProjectileHit Hit;
            internal bool LocalOnly;
            internal readonly Dictionary<int, int> Armed = new Dictionary<int, int>();
        }
        private static readonly List<HitFrame> _hitStack = new List<HitFrame>();
        private static int _currentArmClaim;
        private static int _claimStartDepth;
        private static int _skipLines;
        private static int _prefixFaults;
        private static int _startContained;      // fix pass 4: faults contained inside the running claim start
        private static string _startFirstFault;  // that start's first fault of any kind, "where:Type"

        internal static void HitEnter(ProjectileHit ph)
        {
            try
            {
                var f = new HitFrame { Hit = ph };
                f.LocalOnly = ph != null && ph.view != null && ph.view.IsMine && !ph.sendCollisions;
                _hitStack.Add(f);
            }
            catch { }
        }

        internal static void HitExit(ProjectileHit ph)
        {
            try
            {
                for (int i = _hitStack.Count - 1; i >= 0; i--)
                    if (ReferenceEquals(_hitStack[i].Hit, ph)) { _hitStack.RemoveRange(i, _hitStack.Count - i); return; }
            }
            catch { }
        }

        private static HitFrame FrameFor(ProjectileHit ph)
        {
            for (int i = _hitStack.Count - 1; i >= 0; i--)
                if (ReferenceEquals(_hitStack[i].Hit, ph)) return _hitStack[i];
            return null;
        }

        /// <summary>RayHitPoison.DoHitEffect's prefix. On the VICTIM's seat, a
        /// broadcast hit by another seat's bullet takes the shared TryStart and
        /// loses only its poison to a claim that already started the pair. On
        /// the SHOOTER's seat, a hit this seat ran locally without
        /// broadcasting arms one claim per Hit call and victim. False skips
        /// this poison effect only: when TryStart refused it, or when a fault
        /// came before that decision with a claim already started in this
        /// room (PrefixFaultDecision). The skip line and the arming run after
        /// the decision under HookGuard.Prefix (V4 B7), so no fault in them
        /// reverses it.</summary>
        internal static bool PoisonEffectEnter(RayHitPoison fx, HitInfo hit, out int prevArm)
        {
            prevArm = _currentArmClaim;
            ProjectileHit ph = null;
            PhotonView pv = null, vv = null;
            return HookGuard.Prefix(
                () =>
                {
                    if (fx == null || hit == null || hit.transform == null) return true;
                    ph = fx.GetComponentInParent<ProjectileHit>();
                    vv = hit.transform.GetComponent<PhotonView>();
                    if (ph == null || vv == null) return true;
                    pv = ph.view;
                    if (vv.IsMine && pv != null && !pv.IsMine && _claimStartDepth == 0)
                        return _claims.TryStart(ph.GetInstanceID(), vv.ViewID, StartPath.Broadcast);
                    return true;
                },
                ex => PrefixFaultDecision(ex),
                run =>
                {
                    if (!run)
                    {
                        // Fix pass 4 (M2): inside a claim's own start the decision
                        // is always "run", so a skip there comes only from a
                        // contained prefix fault, which that claim's line counts.
                        if (_claimStartDepth > 0) return;
                        if (_skipLines < 20)
                        {
                            _skipLines++;
                            Plugin.Log.LogInfo("[POISON-CLAIM] broadcast poison skipped proj="
                                + ClaimLine.N(pv != null ? pv.ViewID : -1) + " victim=" + ClaimLine.N(vv != null ? vv.ViewID : -1)
                                + ": a claim already started this bullet's poison on this victim");
                        }
                        return;
                    }
                    ArmEffect(ph, pv, vv, hit);
                });
        }

        /// <summary>The arm marker for the streams this poison effect starts
        /// (V4 B8): a local-only arm's claim id on the shooter's seat, else
        /// SilentArm.Broadcast. A claim's own start (inside OnClaim) keeps the
        /// marker it found.</summary>
        private static void ArmEffect(ProjectileHit ph, PhotonView pv, PhotonView vv, HitInfo hit)
        {
            if (_claimStartDepth > 0) return;
            _currentArmClaim = SilentArm.Broadcast;
            if (ph == null || vv == null) return;
            HitFrame f = FrameFor(ph);
            if (f == null || !f.LocalOnly || vv.IsMine) return;
            if (hit.transform.GetComponent<DamageOverTime>() == null) return;
            int armed;
            if (f.Armed.TryGetValue(vv.ViewID, out armed)) { _currentArmClaim = armed; return; }
            armed = ShooterArm(ph, pv, vv);
            f.Armed[vv.ViewID] = armed;
            _currentArmClaim = armed;
        }

        internal static void PoisonEffectExit(int prevArm) { _currentArmClaim = prevArm; }

        /// <summary>The poison-effect prefix faulted before its start decision
        /// (V4 B5): skip when a claim already started in this room, else run as
        /// vanilla with the seat saturated so no claim starts after it. Fix
        /// pass 4 (M2): inside a claim's own start the fault is that claim's,
        /// counted on its one line (ClaimStartFault), and writes no room line;
        /// elsewhere (a broadcast or local hit, no received claim) the room
        /// line stays, capped at 20 per room.</summary>
        internal static bool PrefixFaultDecision(Exception ex)
        {
            bool run;
            try { run = _claims.FaultBeforeStart(); } catch { run = false; }
            try
            {
                if (ClaimStartFault("prefix", ex)) return run;
                _prefixFaults++;
                if (_prefixFaults <= 20)   // bounded like the skip lines; n counts every fault
                    Plugin.Log.LogWarning("[POISON-CLAIM] poison prefix faulted before its start decision: "
                        + (run ? "ran, claims off" : "skipped") + " n=" + ClaimLine.N(_prefixFaults));
            }
            catch { }
            return run;
        }

        /// <summary>One local-only poison arm: exactly one terminal line with
        /// its tuple, on every path (V4 B6). A fault before the decision still
        /// consumes a claim id and names the fault.</summary>
        private static int ShooterArm(ProjectileHit ph, PhotonView pv, PhotonView vv)
        {
            int claimId = 0, projView = -1, victimView = -1;
            string outcome;
            try
            {
                projView = pv != null ? pv.ViewID : -1;
                victimView = vv.ViewID;
                string why;
                bool on = V3On(out why);
                LifeEpoch ep;
                bool known = _ledger.FenceOf(victimView, out ep);
                int owner = vv.Owner != null ? vv.Owner.ActorNumber : -1;
                bool ownerAcked = owner > 0 && _act.IsAcked(owner);
                string drop = _claims.ShooterArm(on, why, ownerAcked, known, ph.GetInstanceID(), victimView, NowMs(),
                    out claimId);
                if (drop != null) outcome = ClaimLine.Outcome(drop);
                else
                {
                    int nPoison = 0;
                    try { nPoison = ph.GetComponentsInChildren<RayHitPoison>(true).Length; } catch { }
                    bool sent = owner > 0 && RaiseTo(V3Wire.Claim(victimView, projView, claimId,
                        PhotonNetwork.ServerTimestamp, (byte)Math.Min(nPoison, 255), ep), new[] { owner });
                    outcome = sent ? "sent" : "send-failed";
                }
            }
            catch (Exception ex)
            {
                string fault = "fault:" + ex.GetType().Name;
                if (claimId == 0) _claims.ShooterArm(false, fault, false, false, 0, victimView, 0, out claimId);
                outcome = ClaimLine.Outcome(fault);
            }
            try { Plugin.Log.LogInfo(ClaimLine.Arm(LocalActor(), claimId, projView, victimView, outcome)); } catch { }
            return claimId;
        }

        /// <summary>The victim's seat: one claim event from the dispatcher
        /// (OnEvent hands every current-protocol claim here, a truncated one
        /// included: M1). ClaimCore.Receive takes the per-sender rate admission
        /// first, before any per-claim step (M2); an admitted claim gets exactly
        /// one line with its tuple and one named terminal result (V4 B6), and a
        /// claim past the rate is counted in that sender's per-second aggregate
        /// line. The fill below is the fact collection Handle runs after the
        /// claim id is consumed, so a fault in it is that id's terminal result
        /// "fault:&lt;type&gt;" and a repeat of the id is "dup".</summary>
        private static void OnClaim(int sender, object[] a)
        {
            PhotonView vv = null;
            RayHitPoison[] poisons = null;
            try
            {
                _claims.Receive(sender, a, NowMs(), c =>
                {
                    string why;
                    c.GateOn = V3On(out why);
                    c.GateWhy = why;
                    c.SenderAcked = _act.IsAcked(sender);
                    vv = PhotonView.Find(c.VictimView);
                    c.VictimFound = vv != null;
                    c.VictimIsMine = vv != null && vv.IsMine;
                    PhotonView pv = PhotonView.Find(c.ProjView);
                    ProjectileHit ph = pv != null ? pv.GetComponent<ProjectileHit>() : null;
                    c.ProjFound = ph != null;
                    c.ProjOwner = pv != null && pv.Owner != null ? pv.Owner.ActorNumber : -1;
                    poisons = ph != null ? ph.GetComponentsInChildren<RayHitPoison>(true) : null;
                    c.PoisonChildren = poisons != null ? poisons.Length : 0;
                    c.ProjInstance = ph != null ? ph.GetInstanceID() : 0;
                    c.Live = vv != null && LiveReplica(vv);
                    LifeEpoch ve;
                    c.VictimFenceKnown = _ledger.FenceOf(c.VictimView, out ve);
                    c.VictimEpoch = ve;
                }, claimId => StartClaim(claimId, vv, poisons));
            }
            catch { }
            DrainClaimLines();
        }

        /// <summary>Writes the claim evidence lines ClaimCore queued, in order.</summary>
        private static void DrainClaimLines()
        {
            try
            {
                foreach (string line in _claims.Lines) Plugin.Log.LogInfo(line);
            }
            catch { }
            try { _claims.Lines.Clear(); } catch { }
        }

        /// <summary>A started claim runs the bullet's poison effects on this
        /// victim; the outcome (ClaimLine.Started) counts the streams it opened
        /// with their first and last id, the children it ran, the children
        /// that threw, the faults contained inside the start (a child's prefix,
        /// the DOT scheduler, a stream's or tick sound's first step) and the
        /// first fault of any kind, in a bounded field of the claim's one line.</summary>
        private static string StartClaim(int claimId, PhotonView vv, RayHitPoison[] poisons)
        {
            // Fix pass 3/4 (M2): no fault inside the start writes a line of its
            // own; the claim's one recv line carries the counts and the first
            // fault's place and type (ClaimLine.Started, bounded).
            int first = _nextStream, children = 0, threw = 0, contained = 0;
            string firstFault = null;
            int outerContained = _startContained;
            string outerFirst = _startFirstFault;
            _startContained = 0;
            _startFirstFault = null;
            try
            {
                try
                {
                    _claimStartDepth++;
                    try
                    {
                        var hit = new HitInfo { transform = vv.transform, point = vv.transform.position };
                        foreach (var c in poisons)
                        {
                            if (c == null) continue;
                            children++;
                            try { c.DoHitEffect(hit); }
                            catch (Exception ex) { threw++; NoteFirstFault("child", ex); }
                        }
                    }
                    finally { _claimStartDepth--; }
                }
                catch (Exception ex) { return ClaimLine.StartFault(ex.GetType().Name); }
                contained = _startContained;
                firstFault = _startFirstFault;
            }
            finally
            {
                _startContained = outerContained;
                _startFirstFault = outerFirst;
            }
            return ClaimLine.Started(_nextStream - first, first, children, threw, contained, firstFault);
        }

        /// <summary>Fix pass 4 (M2): a fault contained inside a claim's own
        /// start (a child's prefix, the DOT scheduler, a stream's or tick
        /// sound's first step) is that claim's: counted for its one recv line
        /// and never written on a line of its own. False outside a claim's
        /// start: the caller keeps its own evidence.</summary>
        internal static bool ClaimStartFault(string where, Exception ex)
        {
            if (_claimStartDepth <= 0) return false;
            _startContained++;
            NoteFirstFault(where, ex);
            return true;
        }

        private static void NoteFirstFault(string where, Exception ex)
        {
            if (_startFirstFault == null) _startFirstFault = where + ":" + (ex != null ? ex.GetType().Name : "unknown");
        }

        /// <summary>Fix pass 4 (M2): a coroutine started inside a claim's own
        /// start has its steps contained, so a fault in its first step (run
        /// synchronously by StartCoroutine, inside the start) is counted on the
        /// claim's line instead of being logged by Unity. A later step's fault
        /// is logged as Unity would log it. Outside a claim's start the
        /// coroutine is returned unchanged.</summary>
        internal static IEnumerator ClaimContained(IEnumerator e, string where)
        {
            return _claimStartDepth > 0 && e != null ? StartContained(e, where) : e;
        }

        private static IEnumerator StartContained(IEnumerator e, string where)
        {
            while (true)
            {
                bool more;
                try { more = e.MoveNext(); }
                catch (Exception ex)
                {
                    if (!ClaimStartFault(where, ex)) UnityEngine.Debug.LogException(ex);
                    yield break;
                }
                if (!more) yield break;
                yield return e.Current;
            }
        }

        // ── Tick sound ────────────────────────────────────────────────────
        // Sonigon (SoundEvent / SoundManager) is deliberately NOT referenced by
        // the csproj — same house rule as UnityEngine.UI and TMPro — so the
        // SoundEvent stays an `object` and is played by reflection.
        //
        // Audio is deliberately NOT authoritative and never rides the commit
        // path. Vanilla plays the sound BEFORE attempting the blockable damage,
        // so a blocked tick still ticks audibly; keeping audio local preserves
        // that for free, and avoids three bugs a cached-per-victim SoundEvent
        // caused in the first draft (overlapping poison and Decay streams
        // overwriting each other, blocked ticks falling silent, and a recycled
        // ViewID replaying a previous occupant's sound).
        private static System.Reflection.MethodInfo _playMi;
        private static object _soundManager;

        private static void PlayTick(object sound, Transform at)
        {
            try
            {
                if (sound == null || at == null) return;
                if (_playMi == null)
                {
                    var smType = AccessTools.TypeByName("Sonigon.SoundManager");
                    if (smType == null) return;
                    var instProp = smType.GetProperty("Instance",
                        System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.Static);
                    _soundManager = instProp != null ? instProp.GetValue(null) : null;
                    foreach (var mi in smType.GetMethods())
                    {
                        if (mi.Name != "Play") continue;
                        var ps = mi.GetParameters();
                        if (ps.Length == 2 && ps[1].ParameterType == typeof(Transform)) { _playMi = mi; break; }
                    }
                }
                if (_playMi == null || _soundManager == null) return;
                _playMi.Invoke(_soundManager, new object[] { sound, at });
            }
            catch { }
        }

        /// <summary>Local, non-authoritative tick audio — one per replica, same
        /// cadence and same total count as vanilla.</summary>
        internal static IEnumerator LocalTickSound(DamageOverTime host, CharacterData data,
                                                   object sound, float magnitude,
                                                   float total, float interval)
        {
            if (sound == null || interval <= 0f || total <= 0f) yield break;
            // Mirrors vanilla's float accumulation rather than CeilToInt(total /
            // interval): repeated addition of dpt can run one iteration more
            // than the division suggests, so the tidier arithmetic would drop
            // the last tick's sound on some damage values.
            float dealt = 0f;
            float dpt = magnitude / total * interval;
            if (dpt <= 0f) yield break;
            while (dealt < magnitude)
            {
                if (host == null || data == null) yield break;
                dealt += dpt;
                if (data.isPlaying && !data.dead) PlayTick(sound, host.transform);
                yield return new WaitForSeconds(interval / TimeHandler.timeScale);
            }
        }

        // ── Photon event wiring ───────────────────────────────────────────
        internal static void Hook()
        {
            if (_hooked) return;
            try
            {
                PhotonNetwork.NetworkingClient.EventReceived += OnEvent;
                PhotonNetwork.NetworkingClient.EventReceived += OnVerdictEventData;   // bug 472
                _hooked = true;
            }
            catch (Exception ex) { Plugin.Log.LogWarning("[POISON-SYNC] hook failed: " + ex.Message); }
        }

        private static bool Raise(object[] payload)
        {
            try
            {
                return PhotonNetwork.RaiseEvent(
                    EventCode, payload,
                    // Receivers.All so the AUTHORITY also receives its own event
                    // and commits down the same path as everyone else. Applying
                    // locally at send time instead would give the authority a
                    // different code path, a different ordering, and a second
                    // application when the echo arrives. (Note this is NOT the
                    // same as PUN's RpcTarget.All, which executes locally on the
                    // sender about one round-trip early — a trap next door.)
                    new RaiseEventOptions { Receivers = ReceiverGroup.All },
                    SendOptions.SendReliable);
            }
            catch (Exception ex)
            {
                if (!ClaimStartFault("raise", ex))   // fix pass 4: inside a claim's start, its line counts it
                    Plugin.Log.LogWarning("[POISON-AUTH] raise threw: " + ex.Message);
                return false;
            }
        }

        // Wire format. TYPE 0 carries the stream header AND tick 0's verdict, so
        // there is no interval between "a stream exists" and "tick 0 is decided"
        // — which is what gives the watchdog its full margin.
        //
        //  TYPE 0: 0, PROTO, viewId, streamId, startTs, sliceX, sliceY,
        //          colR, colG, colB, attackerPlayerId, lethal, damageSource,
        //          blocked0, seq                                      (15)
        //  TYPE 1: 1, PROTO, viewId, streamId, tickIndex, blocked, seq  (7)
        //
        // `position` and `damagingWeapon` are deliberately absent: verified
        // against the decompile, HealthHandler.DoDamage's body never reads
        // either. attackerPlayerId STAYS — it drives DealtDamage, i.e. lifesteal,
        // refreshOnDamage, sinceDealtDamage and lastDamagedPlayer. Real gameplay.
        private const byte TypeHeader = 0;
        private const byte TypeTick = 1;

        private static void OnEvent(EventData e)
        {
            if (e.Code != EventCode) return;
            try
            {
                var a = e.CustomData as object[];
                // Kind and protocol are the first two elements: a shorter
                // payload is not a message of this protocol. A longer one of a
                // known kind reaches that kind's own length check (M1: a
                // truncated claim reaches OnClaim and gets its claim line).
                if (a == null || a.Length < 2) return;
                if (!(a[0] is byte) || !(a[1] is byte)) return;
                if ((byte)a[1] != Protocol) return;

                byte kind = (byte)a[0];
                // v3 messages that are not the victim's own verdicts: the start
                // claim (sender = the shooter, checked in OnClaim), the
                // activation handshake (sender = master, or an acknowledging
                // actor) and LIFE (sender = the view's owner, checked in OnLife).
                if (kind == TypeClaim) { OnClaim(e.Sender, a); return; }
                if (kind == TypeActivate) { OnActivate(e.Sender, a); return; }
                if (kind == TypeAck) { OnAck(e.Sender, a); return; }
                if (kind == TypeLife) { OnLife(e.Sender, a); return; }

                // Length must be validated for THIS kind before any indexed read
                // below — the seq read alone is at index 14 on a header.
                if (kind == TypeHeader) { if (a.Length < 15) return; }
                else if (kind == TypeTick) { if (a.Length < 7) return; }
                else if (kind == TypeSummary) { if (a.Length < 18) return; }
                else return;

                int viewId = (int)a[2];
                int streamId = (int)a[3];

                var view = PhotonView.Find(viewId);
                if (view == null) return;

                // Only the victim may speak for the victim. Without this, any
                // client could forge ticks against anyone.
                if (view.Owner == null || view.Owner.ActorNumber != e.Sender)
                {
                    Plugin.Log.LogWarning("[POISON-SYNC] REJECT forged tick: sender=" + e.Sender
                        + " owner=" + (view.Owner != null ? view.Owner.ActorNumber : -1) + " view=" + viewId);
                    return;
                }

                // Fail closed on any capability disagreement. By the atomicity
                // theorem a sender that passes the ownership guard above is read as
                // capable by every receiver, so in the healthy case this is a
                // provable no-op — it exists so that a FUTURE non-atomic read (or a
                // client whose own scheduler failed to attach, which CapableVictim
                // now reports as incapable) drops verdicts instead of applying them
                // on top of a vanilla loop it is also running.
                if (!CapableVictim(view)) return;

                int seq = (int)a[kind == TypeHeader ? 14 : (kind == TypeSummary ? 17 : 6)];
                int last;
                if (_lastSeq.TryGetValue(e.Sender, out last) && !SeqAfter(seq, last)) return;
                _lastSeq[e.Sender] = seq;
                NoteVerdictAfterSilence(e.Sender, viewId, streamId, kind == TypeHeader ? 0 : (kind == TypeTick ? (int)a[4] : -1));

                long key = StreamKey(viewId, streamId);
                StreamRec rec;

                // v3 catch-up: the victim's end-of-stream summary (A1).
                if (kind == TypeSummary) { OnSummaryV3(view, a, viewId, streamId); return; }

                if (kind == TypeHeader)
                {
                    // v3: this seat holds the stream's LIFE message (sent to it
                    // just before this header) and accepts a new record (V4 B1:
                    // an acknowledged activation of its point, a life in that
                    // point, no unstamped boundary seen). The stream goes to the
                    // ledger, which replaces the revive fence below with the
                    // room-common life fence. Otherwise today's path.
                    LifeEpoch epoch;
                    if (_inbox.Take(viewId, streamId, out epoch) && AcceptNewV3(epoch))
                    {
                        _lastHeardServerTs[e.Sender] = PhotonNetwork.ServerTimestamp;
                        var held = _ledger.OnHeader(viewId, streamId, epoch, (bool)a[13],
                            RecFrom(a, 5, view.IsMine), LiveReplica(view), _applier);
                        if (held == null) LedgerRefused(viewId, streamId);
                        DrainRetired();
                        return;
                    }

                    int startTs = (int)a[4];
                    NoteTodayPath(viewId, streamId);   // V4 B3: never caught up on top of today's path

                    // Revive fence. A verdict raised just before a death can
                    // arrive just after the revive and would otherwise damage a
                    // freshly revived player at full health. One room-wide clock,
                    // seconds of margin (death -> point animation -> MapTransition
                    // -> Revive), and unset by default so a late joiner drops
                    // nothing.
                    int reviveTs;
                    if (_reviveServerTs.TryGetValue(viewId, out reviveTs) && ServerTsAfter(reviveTs, startTs))
                    {
                        Plugin.Log.LogInfo("[POISON-SYNC] revive-fence drop v" + viewId + "/s" + streamId);
                        return;
                    }

                    _lastHeardServerTs[e.Sender] = PhotonNetwork.ServerTimestamp;
                    rec = new StreamRec
                    {
                        Slice = new Vector2((float)a[5], (float)a[6]),
                        Color = new Color((float)a[7], (float)a[8], (float)a[9], 1f),
                        AttackerId = (int)a[10],
                        Lethal = (bool)a[11],
                        DamageSource = (byte)a[12],
                        Seq = ++_recSeq,
                    };
                    _streams[key] = rec;
                    EvictOldestStreams();
                    Apply(view, rec, (bool)a[13], viewId, streamId, 0);
                    return;
                }

                if (_ledger.Find(viewId, streamId) != null)
                {
                    _lastHeardServerTs[e.Sender] = PhotonNetwork.ServerTimestamp;
                    _ledger.OnTick(viewId, streamId, (int)a[4], (bool)a[5], LiveReplica(view), _applier);
                    DrainRetired();
                    return;
                }

                if (!_streams.TryGetValue(key, out rec))
                {
                    // Reliable delivery means this is not a lost header — it was
                    // revive-fenced, orphan-fenced or deduped, so this stream is
                    // deliberately not ours to apply.
                    return;
                }
                _lastHeardServerTs[e.Sender] = PhotonNetwork.ServerTimestamp;
                Apply(view, rec, (bool)a[5], viewId, streamId, (int)a[4]);
            }
            catch (Exception ex) { Plugin.Log.LogWarning("[POISON-SYNC] apply failed: " + ex.Message); }
        }

        private static void Apply(PhotonView view, StreamRec rec, bool blocked,
                                  int viewId, int streamId, int tick)
        {
            if (blocked) { rec.Blocked++; return; }   // consumed, no damage — the vanilla semantic
            rec.Accepted++;
            ApplyCommitted(view, rec, viewId, streamId, tick, false);
        }

        /// <summary>One committed tick, on time: today's application. The v3
        /// ledger calls it for a tick it releases while the replica is live
        /// (v3=true changes only the spectator path's room-rule refusal, which
        /// then shares DamageRulesGate's own predicate).</summary>
        private static void ApplyCommitted(PhotonView view, StreamRec rec,
                                           int viewId, int streamId, int tick, bool v3)
        {
            var hh = view.GetComponent<HealthHandler>();
            if (hh == null)
            {
                // Permanent single-client under-damage with no retry — a failure
                // the pre-protocol baseline structurally could not have. Never
                // swallow this quietly.
                Plugin.Log.LogError("[POISON-SYNC] DROPPED tick v" + viewId + "/s" + streamId
                    + "/t" + tick + ": no HealthHandler — this client will read low on damage");
                return;
            }

            // Aug 11 spectator fix (playtest item 2, r2 HIGH): a spectator
            // seat NEVER calls DoDamage — always the direct display subtract.
            // DoDamage broadcasts the ownerless RPCA_Die(All) from ANY replica
            // whose local health crosses zero (the file-header hazard), and
            // with the revive fence deleted, stale in-flight ticks landing
            // after our belated Revive could accumulate a real fighter's
            // death FROM THE OBSERVER SEAT. Bypassing DoDamage entirely makes
            // that structurally impossible: health is clamped at 1 hp, so a
            // kill is only ever rendered by the fighters' own death RPC. It
            // also fixes the reported symptom — DoDamage's silent gates
            // (!isPlaying during our lagging transitions) ate every verdict
            // and the bar never moved. Cost on this seat only: no damage
            // flash. Attacker LIFESTEAL is rendered explicitly below (bug
            // 202 — the original "no attacker-lifesteal" cost proved
            // unacceptable: a Leech/Parasite build read as pinned at 1 HP).
            Player attacker = null;
            try
            {
                if (rec.AttackerId >= 0 && PlayerManager.instance != null)
                    foreach (var p in PlayerManager.instance.players)
                        if (p != null && p.PlayerID == rec.AttackerId) { attacker = p; break; }
            }
            catch { }

            if (RoomActors.LocalIsSpectator)
            {
                try
                {
                    var cds = view.GetComponent<CharacterData>();
                    // Room rules (§5.3, addendum A2): a teammate's tick in a
                    // friendly-fire-OFF room moves no health on the fighter
                    // seats — the DoDamage gate skips the whole body, DealtDamage
                    // included — so the observer consumes the SAME verdict and
                    // renders nothing: no health change, no bar tick, no
                    // lifesteal credit. Consumed (not deferred): the tick is
                    // accounted for exactly as on a fighter seat.
                    // v3 streams (amendments 4.8): the spectator consumes every
                    // tick DamageRulesGate refuses on the fighter seats
                    // (quarantine and sudden death too), not friendly fire alone.
                    bool ffSuppressed = false;
                    try
                    {
                        ffSuppressed = cds != null && (v3
                            ? DamageRulesGate.Refuses(hh, attacker)
                            : RoomRules.SuppressTeammateDamage(attacker, view.GetComponent<Player>()));
                    }
                    catch { ffSuppressed = false; }
                    if (cds != null && !ffSuppressed)
                    {
                        // Bug 216: an accepted verdict is authenticated above
                        // as coming from THIS victim's owner. Do not veto it on
                        // the observer replica's dead/isRespawning bits: those
                        // bits are local lifecycle state, so one spectator
                        // replica can miss/lag its Revive while the real fighter
                        // is alive and publishing. That produced the exact
                        // per-victim accepted>applied split in SPECT-EATEN.
                        // AuthoritativeDot stops publishing from a dead/non-
                        // playing victim and death/revive stop its host
                        // coroutine; this seat's stale flags add no authority.
                        // The direct subtract plus 1-HP floor remains the #338
                        // structural kill fence — never route this through
                        // DoDamage and never let this display path reach zero.
                        if (cds.dead || hh.isRespawning)
                            VanillaFixSupport.DiagLimited(
                                "spect-local-lifecycle-ignored",
                                "[POISON-SYNC] SPECT-LOCAL-LIFECYCLE v" + viewId
                                + "/s" + streamId + "/t" + tick
                                + " dead=" + (cds.dead ? 1 : 0)
                                + " respawning=" + (hh.isRespawning ? 1 : 0)
                                + " — authoritative display verdict applied",
                                20);

                        float preTick = cds.health;
                        float nh = cds.health - rec.Slice.magnitude;
                        cds.health = nh < 1f ? 1f : nh;
                        rec.Applied++;
                        // Owner item 3 (Aug 30): the red "recently lost"
                        // trailing segment. The ONLY thing the fighter-seat
                        // damage path does to the health bar is
                        // HealthBar.TakeDamage — a single sinceDamage=0
                        // write (HealthBar.cs:54-57) — so calling it here
                        // gives exact fighter parity (vanilla DOT ticks it
                        // once per DoDamage too). Display-only: touches no
                        // state beyond the bar's own timer, so the #338
                        // observer fence above is untouched. Gated on an
                        // ACTUAL drop (design review, Aug 30): at the 1-HP
                        // clamp nothing was lost, and arming the timer there
                        // would paint a phantom red segment.
                        if (cds.health < preTick)
                        {
                            // v1.41.0 item 21: the damage number for this
                            // tick, display only. Health before and after this
                            // write, so the number is the APPLIED drop (the
                            // 1-HP floor already taken): what every fighter
                            // seat measures through DoDamage's own clamp. Its
                            // own try, ahead of the bar companion and apart
                            // from it (build R2 HC): a throw in the optional
                            // bar must not cost a committed tick its number.
                            try
                            {
                                DamageNumbers.NoteDirectDrop(view, preTick, cds.health);
                            }
                            catch { }
                            try
                            {
                                var hbBar = view.GetComponentInChildren<HealthBar>(true);
                                if (hbBar != null) hbBar.TakeDamage(default, false);
                            }
                            catch { }
                        }
                        // Bug 202: render the ATTACKER's LIFESTEAL for this
                        // tick — and ONLY lifesteal. Fighter seats get the
                        // full DealtDamage chain via DoDamage, so a
                        // Leech/Parasite build healed on every fighter's
                        // screen while this seat (which deliberately bypasses
                        // DoDamage — see the header hazard) rendered only the
                        // down-ticks: the holder read as pinned at 1 HP all
                        // game. Invoking the FULL DealtDamage chain here was
                        // REJECTED in cross-review (Codex, Aug 11) and
                        // RE-AFFIRMED at the bug-216 fix (Aug 14 — an author
                        // pass tried to "restore" the full chain from a
                        // mis-stated brief; this comment is the record of why
                        // not): it also walks arbitrary DealtDamageEffects,
                        // and SpawnObjectOnDealDamage keeps per-seat THRESHOLD
                        // state before spawning objects and dealing more
                        // damage — a mid-game-join observer's accumulator is
                        // never in sync, so its spawns would diverge, the
                        // exact class this protocol exists to remove. The two
                        // vanilla heal mechanisms are the stats.lifeSteal
                        // float and the LifeSteal DealtDamageEffect
                        // (CharacterStatModifiers.cs:129-131, LifeSteal.cs)
                        // — render both, heal-only. Heal only ADDS health
                        // (#338 untouched) and vanilla gates lifesteal on
                        // !selfDamage, mirrored here.
                        try
                        {
                            var victim = cds.player;
                            if (attacker != null && victim != null
                                && !ReferenceEquals(attacker, victim)
                                && attacker.data != null && attacker.data.stats != null)
                            {
                                float healMag = rec.Slice.magnitude
                                    * attacker.data.stats.lifeSteal;
                                try
                                {
                                    foreach (var lsc in attacker.GetComponentsInChildren<LifeSteal>())
                                        if (lsc != null)
                                            healMag += rec.Slice.magnitude * lsc.multiplier;
                                }
                                catch { }
                                if (healMag > 0f && attacker.data.healthHandler != null)
                                    attacker.data.healthHandler.Heal(healMag);
                            }
                        }
                        catch { }
                        // Bug 241: also render the attacker's REFRESH (block
                        // back when dealing damage). Same class as the
                        // lifesteal above: on fighter seats the
                        // DoDamage->DealtDamage chain fires the card's
                        // DealtDamageTrigger -> ResetBlock.Go() ->
                        // Block.ResetCD, so the holder's block came back on
                        // every DOT tick everywhere EXCEPT this seat — with
                        // Poison builds virtually ALL damage rides the DOT
                        // path, so spectators watched a block that never
                        // recharged (Spirit's report). Deliberately OUTSIDE
                        // the lifesteal's attacker!=victim guard (client
                        // review find 3): vanilla's DealtDamageTrigger fires
                        // on SELF-damage too (only lifesteal gates on
                        // !selfDamage), so a reflected self-DOT resets block
                        // on fighter seats and must here as well. ResetCD is
                        // pure local cooldown-display state: spawns nothing,
                        // damages nothing (#338 untouched), and keeps the
                        // full-chain rejection above intact.
                        try
                        {
                            if (attacker != null && attacker.data != null)
                            {
                                var blk = attacker.data.block;
                                if (blk != null)
                                    foreach (var rb in attacker.GetComponentsInChildren<ResetBlock>())
                                        if (rb != null) { blk.ResetCD(false); break; }
                            }
                        }
                        catch { }
                    }
                }
                catch { }
                return;
            }

            float hpBefore = 0f;
            try { var cd = view.GetComponent<CharacterData>(); if (cd != null) hpBefore = cd.health; } catch { }

            // ignoreBlock: true — the block decision was already made, once, by
            // the only client entitled to make it. Re-checking here would
            // reintroduce the per-replica disagreement this file exists to remove.
            // Room rules (§5.3): a teammate's tick in a friendly-fire-OFF room
            // is refused inside DoDamage by DamageRulesGate (the attacker rides
            // the call), so this seat and the observer seat above reach the
            // same verdict from the same predicate; hpBefore/Applied below
            // then read "no movement", which is the truth.
            hh.DoDamage(rec.Slice, Vector2.zero, rec.Color, null, attacker,
                        healthRemoval: true, lethal: rec.Lethal, ignoreBlock: true,
                        damageSource: (HealthHandler.DamageSource)rec.DamageSource);

            // Count APPLIED only when HP actually moved. DoDamage silently no-ops
            // while dead/respawning, and a tally that counts the CALL rather than
            // the EFFECT reads as agreement when there is none.
            try
            {
                var cd2 = view.GetComponent<CharacterData>();
                if (cd2 != null && cd2.health < hpBefore - 0.0001f) rec.Applied++;
            }
            catch { }
        }

        /// <summary>Vanilla's float loop exactly (no rounded tick count, no clamped
        /// final tick) so totals and durations are unchanged. The only difference is
        /// that the block verdict is decided HERE, once, and published — instead of
        /// being re-derived by every replica against its own copy of the block
        /// window.</summary>
        internal static IEnumerator AuthoritativeDot(
            DamageOverTime host, CharacterData data, PhotonView view,
            Vector2 damage, float time, float interval, Color color,
            Player damagingPlayer, bool lethal, int damageSource)
        {
            int stream = _nextStream++;
            int viewId = view.ViewID;
            int attackerId = damagingPlayer != null ? damagingPlayer.PlayerID : -1;

            // STREAM START, captured before the loop and before any raise — NOT the
            // publish time. Its live consumer is the receive path's REVIVE FENCE
            // (drop verdicts from a stream that began before the victim's latest
            // revive). The watchdog this stamp originally served was deleted —
            // see the design record at the top of this file.
            int streamStartTs = PhotonNetwork.ServerTimestamp;

            float damageToDeal = Quantise(damage.magnitude);
            float dpt = damageToDeal / time * interval;
            if (dpt <= 0f) yield break;

            Vector2 slice = damage.normalized * dpt;
            float damageDealt = 0f;
            int tick = 0, blockedCount = 0, failedSends = 0;
            bool honor = HonorBlock();

            // v3 (amendments A1, A2b, A4, V4 B1/B3): decided ONCE per stream,
            // here, by the victim, and carried by its LIFE message. It needs the
            // activation (V3On, bound to this seat's point), this seat's own
            // life epoch for its view lying in that point, a free slot under
            // the bound on concurrently open v3 streams, and room in the
            // retained state for this life.
            string v3Why;
            LifeEpoch epoch = default(LifeEpoch);
            bool v3 = V3On(out v3Why);
            if (v3 && !_ledger.FenceOf(viewId, out epoch)) v3 = false;
            if (v3 && !_ledger.InPoint(epoch)) v3 = false;
            if (v3)
            {
                long now = NowMs();
                long span = (long)(time / Mathf.Max(TimeHandler.timeScale, 0.01f) * 1000f) + 1000L;
                if (!_ledger.AdmitV3Stream(now, now + span)) v3 = false;
            }
            // The LIFE addressees: acknowledged actors present now, this seat
            // included (its own echo goes through its ledger too).
            int[] presentAtStart = PresentActors();
            int[] lifeTargets = v3 ? _act.AckedPresent(presentAtStart) : null;
            if (v3 && Array.IndexOf(lifeTargets, LocalActor()) < 0) v3 = false;
            long openKey = StreamKey(viewId, stream);
            Kept ov = null;
            if (v3)
            {
                ov = _retainer.Begin(viewId, stream, _ledger.PointEpoch, epoch, lifeTargets, presentAtStart,
                    new SummaryData
                    {
                        SliceX = slice.x, SliceY = slice.y, R = color.r, G = color.g, B = color.b,
                        AttackerId = attackerId, Lethal = lethal, DamageSource = damageSource,
                    });
                if (ov == null) v3 = false;
            }
            // The stream's send sequence (fix pass 2, H1): LIFE, header, ticks,
            // close; a header that was not sent, or a fence this seat could not
            // record, retires it and nothing more is sent for it.
            var send = new StreamSend(viewId, ov);
            if (ov != null) _openV3[openKey] = send;

            while (damageDealt < damageToDeal)
            {
                // A v3 stream sends its catch-up at every exit (CloseV3); a
                // stop by dot.StopAllCoroutines() is closed by FlushOpenV3.
                if (host == null || data == null || view == null) { CloseV3(openKey); yield break; }
                // Narrow the emit-then-die race to sub-frame. Receivers also
                // no-op via DoDamage's own guard, but not emitting is cheaper.
                if (data.dead || !data.isPlaying) { CloseV3(openKey); yield break; }
                // A retired stream sends no later tick (it is out of _openV3
                // and the retained state already, so no summary or replay).
                if (!send.MaySendTick)
                {
                    Plugin.Log.LogWarning("[POISON-AUTH] STREAM RETIRED v" + viewId + "/s" + stream + " at t" + tick
                        + " why=" + send.RetiredWhy + " — nothing more is sent for it");
                    yield break;
                }

                damageDealt += dpt;

                bool blocked = false;
                float sinceBlock = -1f;
                try
                {
                    var block = data.block;
                    if (block != null)
                    {
                        sinceBlock = block.sinceBlock;
                        blocked = block.IsBlocking() && honor;
                    }
                }
                catch { }
                if (blocked) blockedCount++;

                bool sent;
                // v3: the LIFE message goes first, addressed to the acknowledged
                // actors only, on the same reliable channel as the header that
                // follows; the header itself is today's 15 elements to all. If
                // LIFE cannot be sent the stream is today's everywhere.
                if (tick == 0 && send.V3)
                {
                    bool lifeSent = RaiseTo(V3Wire.Life(viewId, stream, epoch), lifeTargets);
                    if (!send.AfterLife(_retainer, lifeSent))
                    {
                        _openV3.Remove(openKey);
                        v3 = false;
                    }
                }

                if (tick == 0)
                {
                    sent = Raise(new object[]
                    {
                        TypeHeader, Protocol, viewId, stream, streamStartTs,
                        slice.x, slice.y, color.r, color.g, color.b,
                        attackerId, lethal, (byte)damageSource, blocked, _nextSeq++
                    });
                    // H1: a header that was not sent created no record anywhere,
                    // so the stream is retired: no later tick, no summary and no
                    // replay for it (the only other ways a record is created),
                    // and every seat leaves its health unchanged.
                    if (!send.AfterHeader(_retainer, sent)) _openV3.Remove(openKey);
                }
                else
                {
                    sent = Raise(new object[]
                    {
                        TypeTick, Protocol, viewId, stream, tick, blocked, _nextSeq++
                    });
                }

                if (!sent)
                {
                    // RaiseEvent can return false WITHOUT throwing. The tick is
                    // already consumed and the event is the sole commit path, so
                    // a dropped send is consistent under-damage for EVERYONE
                    // including us. Log it loudly; NEVER fall back to applying
                    // locally, which would damage only this client and recreate
                    // the divergence this whole design exists to remove.
                    failedSends++;
                    Plugin.Log.LogWarning("[POISON-AUTH] SEND FAILED v" + viewId + "/s" + stream
                        + "/t" + tick + " — tick lost for everyone");
                }
                if (blocked)
                    Plugin.Log.LogInfo("[POISON-AUTH] BLOCK v" + viewId + "/s" + stream + "/t" + tick
                        + " sinceBlock=" + sinceBlock.ToString("0.000") + " dmg=" + dpt.ToString("0.00"));
                // The catch-up names only ticks that went out: a failed send was
                // lost for every seat, the victim's own echo included.
                send.AfterTick(tick, blocked, sent);

                tick++;
                yield return new WaitForSeconds(interval / TimeHandler.timeScale);
            }

            CloseV3(openKey);

            StreamRec rec;
            _streams.TryGetValue(StreamKey(viewId, stream), out rec);
            var lrec = v3 ? _ledger.Find(viewId, stream) : null;
            int recvAccepted = lrec != null ? lrec.Committed.Count : (rec != null ? rec.Accepted : -1);
            int recvBlocked = lrec != null ? lrec.Blocked.Count : (rec != null ? rec.Blocked : -1);
            var lpay = lrec != null ? lrec.Payload as StreamRec : null;
            int hpApplied = lpay != null ? lpay.Applied : (rec != null ? rec.Applied : -1);
            Plugin.Log.LogInfo("[POISON-SYNC] COMPLETE v" + viewId + "/s" + stream
                + " honor=" + honor + " v3=" + (v3 ? 1 : 0) + " epoch=" + (v3 ? epoch.ToString() : "-")
                + " sent=" + tick + " blocked=" + blockedCount
                + " failedSends=" + failedSends
                + " recvAccepted=" + recvAccepted
                + " recvBlocked=" + recvBlocked
                + " hpApplied=" + hpApplied);
        }

        /// <summary>A replica's PURE OBSERVER for the victim's stream. It applies
        /// NOTHING and it can apply nothing — the committed events are the sole
        /// commit path, which is what makes every client agree by construction.
        ///
        /// Its only job is to notice a capable victim that produces no verdicts at
        /// all and say so once, for the anti-cheat pipeline. A log line cannot
        /// desynchronise anyone, which is exactly why this is the whole of it:
        /// every version of this coroutine that also APPLIED damage was a health
        /// divergence bug (see the SilenceReportMs note at the top of the file).
        ///
        /// It exists as a coroutine rather than a timer because vanilla's RPCA_Die,
        /// RPCA_Die_Phoenix and Revive all call dot.StopAllCoroutines() on the host,
        /// so a stream that legitimately ends early takes its observer with it and
        /// cannot produce a false report.</summary>
        // ── Round-boundary orphan window (bug 221, review-round-1 shape) ──
        // OPENED by StaleProjectileSweepPatch.Schedule (point-over RPC +
        // MovePlayers, the two boundary signals every mode fires — FFA's
        // prefix replaces RPCA_NextRound's body but postfixes still run,
        // #352) with a CEILING, and CLOSED ~1s after the battle actually
        // resumes (GameStateWatcher's battleOngoing rising edge). Review r1
        // killed the flat-window draft: battle can resume ~2s after
        // MovePlayers, so a constant long window suppressed up to ~2.6s of
        // genuine combat evidence, while a short one re-opens the false
        // accusations. The resume edge is the only correct end; the ceiling
        // exists solely so a mode/path that never flips battleOngoing cannot
        // wedge the window open.
        // A DOT stream that ARMS inside the window is a boundary orphan: a
        // leftover hit landing after the revives, which the victim's
        // authority will never honor (its own copy of the bullet never hit,
        // or its publisher gate is closed during the transition).
        private static float _boundaryWindowUntil = -999f;
        private const float BoundaryOrphanCeilingSec = 6f;
        private const float PostResumeGraceSec = 1f;
        // Monotonic boundary counter (bug 225 follow-up): the arming-time
        // window below cannot see a stream that armed in live combat and was
        // then orphaned by the NEXT boundary (the victim's revive kills its
        // publisher mid-stream) — 4 of bug-225's 18 accusations fired during
        // the pick phase for exactly that shape. ShadowDot captures this
        // counter at arming and reports only if no boundary intervened.
        private static int _boundaryGen;
        internal static int BoundaryGen => _boundaryGen;
        internal static void NoteRoundBoundary()
        {
            // ACCEPTED RESIDUAL (review r2 LOW): FFA SPECTATOR seats suppress
            // both engines that flip battleOngoing, so on that one seat the
            // window always runs to the ceiling and early-combat silence
            // telemetry is lost. The fighters' seats — the ones whose reports
            // the anti-cheat pipeline actually needs — are unaffected, and a
            // spectator's shadow report is redundant with theirs.
            _boundaryGen++;
            float until = Time.realtimeSinceStartup + BoundaryOrphanCeilingSec;
            if (until > _boundaryWindowUntil) _boundaryWindowUntil = until;
        }
        internal static void NoteBattleResumed()
        {
            // TIGHTEN only — a resume edge must never extend a window that
            // is already closed or closing sooner.
            float until = Time.realtimeSinceStartup + PostResumeGraceSec;
            if (until < _boundaryWindowUntil) _boundaryWindowUntil = until;
        }
        internal static bool InBoundaryOrphanWindow()
            => Time.realtimeSinceStartup < _boundaryWindowUntil;

        internal static IEnumerator ShadowDot(
            DamageOverTime host, CharacterData data, PhotonView view,
            Vector2 damage, float time, float interval)
        {
            int viewId = view.ViewID;
            int actor = view.Owner != null ? view.Owner.ActorNumber : -1;
            int anchor = PhotonNetwork.ServerTimestamp;
            int boundaryGenAtArm = _boundaryGen;
            // Bar P1 (V4 B8): armed by a local-only poison arm (its claim id),
            // inside a poison effect of a broadcast hit (SilentArm.Broadcast),
            // or outside any poison effect (0: Decay or another caller).
            int armClaim = _currentArmClaim;

            // Bug 221 ("knockback but no damage, both clients"): all three
            // production [POISON-SILENT] events sat directly on point
            // transitions, victim identical, PlayerDied adjacent. A stream
            // armed in the boundary window cannot produce a TRUE silence
            // report — the victim's revive killed any real stream it had
            // (this shadow inherits that cleanup only for streams that
            // existed BEFORE the revive), so an orphan's silence is
            // expected and its withheld ticks are vanilla-correct (a DOT
            // cancelled at the boundary deals nothing in vanilla either).
            // Accusing "possible modified client" here was a false
            // positive. Cost: streams armed within ~1s after the battle
            // resumes also skip the report (the resume edge closes the
            // window; a 6s ceiling covers any path with no edge) —
            // acceptable for an anti-cheat telemetry line; genuine
            // mid-battle silence keeps the full accusation path.
            if (InBoundaryOrphanWindow())
            {
                VanillaFixSupport.DiagLimited(
                    "poison-boundary-orphan",
                    "[POISON-BOUNDARY] stream on view=" + viewId
                    + " armed inside the round-boundary window — silence expected, not reported",
                    10);
                yield break;
            }

            float damageToDeal = Quantise(damage.magnitude);
            float dpt = damageToDeal / time * interval;
            if (dpt <= 0f) yield break;

            float damageDealt = 0f;
            bool reported = false;

            while (damageDealt < damageToDeal)
            {
                if (host == null || data == null || view == null) yield break;
                damageDealt += dpt;

                if (!reported)
                {
                    int heard;
                    bool heardSince = _lastHeardServerTs.TryGetValue(actor, out heard)
                                      && ServerTsAfter(heard, anchor);
                    if (!heardSince
                        && ServerTsAfter(PhotonNetwork.ServerTimestamp, unchecked(anchor + SilenceReportMs)))
                    {
                        reported = true;
                        if (boundaryGenAtArm != _boundaryGen)
                        {
                            // A round boundary crossed this stream AFTER it
                            // armed: the victim's publisher was revive-killed
                            // mid-stream (vanilla), so its silence is expected
                            // and the withheld remainder is vanilla-correct —
                            // 4 of bug-225's 18 accusations were exactly this
                            // shape (armed in the final ~1.5s of a point,
                            // reported during the pick phase). The arming-time
                            // window above cannot see this case by definition;
                            // this generation check closes it from the other
                            // side. Genuine mid-battle silence (no boundary
                            // between arming and report) still accuses.
                            VanillaFixSupport.DiagLimited(
                                "poison-boundary-orphan",
                                "[POISON-BOUNDARY] stream on view=" + viewId
                                + " crossed a round boundary after arming — silence expected, not reported",
                                10);
                        }
                        else
                        {
                            // Local observation ONLY (Codex, bug-321 audit): this seat can
                            // prove it RECEIVED nothing, never that nothing was published or
                            // that other seats withheld damage — a victim-side stall, a
                            // relay/path delivery stall, and THIS seat's own receive lag all
                            // print the identical line (the bundle's arrivalGap=13s with
                            // senderGap=0.3s was a delivery stall, not a sender freeze).
                            Plugin.Log.LogWarning("[POISON-SILENT] no verdict received on THIS seat from capable victim view=" + viewId
                                + " actor=" + actor + " within " + SilenceReportMs
                                + "ms of a damage-over-time stream — sender/path/receiver undetermined; "
                                + "damage state on other seats unknown. Correlate across seats before "
                                + "blaming the victim's client."
                                + " arm=" + SilentArm.Label(armClaim));
                            NoteSilence(actor, viewId, anchor);

                        }
                    }
                }

                yield return new WaitForSeconds(interval / TimeHandler.timeScale);
            }
        }
    }

    /// <summary>Revive is where health is re-synchronised across every client
    /// anyway, so it is the natural reset point for all per-stream state. It fires
    /// on every client for every player at every round and game start, via
    /// PlayerManager.RevivePlayers() and PlayerManager.Move.</summary>
    [HarmonyPatch(typeof(HealthHandler), "Revive")]
    internal static class PoisonReviveFencePatch
    {
        [HarmonyPostfix]
        private static void AfterRevive(HealthHandler __instance)
        {
            // Each step contains its own faults (V4 B7): none reaches Revive,
            // and a failing step after the view lookup never skips the next.
            // id stays -2 when the lookup faulted: the revive fence cannot be
            // recorded for an unknown view, so every view's v3 state retires
            // (H2); -1 is a body with no PhotonView, which no v3 state names.
            int id = -2;
            HookGuard.Run(() => { var v = __instance != null ? __instance.GetComponent<PhotonView>() : null; id = v != null ? v.ViewID : -1; });
            HookGuard.Run(() => { if (id == -2) PoisonSync.FenceNotRecorded("revive fence not recorded: view lookup fault"); });
            if (id < 0) return;
            HookGuard.Run(() => PoisonSync.FlushOpenV3(id));     // v3: Revive stopped this view's streams
            HookGuard.Run(() => PoisonSync.OnLocalRevive(id));   // v3 life fence (records of other lives retire)
            HookGuard.Run(() => PoisonSync.ResetForView(id));    // today's records and fence, unchanged
        }

        /// <summary>H2: Revive (or a postfix after it) threw, so the postfix
        /// above may not have recorded the fence: the view's v3 state retires.
        /// Returns the exception it was given.</summary>
        [HarmonyFinalizer]
        private static Exception Threw(HealthHandler __instance, Exception __exception)
        {
            HookGuard.Run(() => { if (__exception != null) PoisonSync.FenceNotRecorded("revive threw", __instance); });
            return __exception;
        }

        /// <summary>#83: v3 uses the revive fence only while this class attached
        /// (PoisonSync.V3PatchesLive).</summary>
        [HarmonyCleanup]
        private static Exception Cleanup(MethodBase original, Exception exception)
        {
            if (original != null) return exception;
            if (exception == null) PoisonSync.ReviveFenceLive = true;
            return exception;
        }
    }

    /// <summary>The single scheduler for the ENTIRE damage-over-time surface.
    ///
    /// DamageOverTime.TakeDamageOverTime has exactly two callers in the game —
    /// RayHitPoison.DoHitEffect (poison bullets) and HealthHandler.TakeDamageOverTime
    /// (the Decay branch, which routes EVERY direct hit on a Decay holder through
    /// the DoT path). Both funnel through here, so a capable victim gets both.
    ///
    /// The inactive-GameObject guard that used to be VanillaFixes.DeadPlayerDotPatch
    /// is folded in as step 1. Two prefixes on one method have UNDEFINED relative
    /// order, so splitting them would let whichever ran first decide the shared
    /// state the other reads.
    ///
    /// NOT because a false return suppresses the sibling: it does not. HarmonyX
    /// runs EVERY prefix on a target and merely ANDs their results into
    /// __runOriginal, so a separate guard prefix returning false could never have
    /// stopped this one running, and each prefix must carry its own guard. An
    /// earlier version of this comment asserted the opposite, which would have
    /// pointed the next maintainer at an unsafe split (VanillaFixes.cs states the
    /// correct rule).</summary>
    [HarmonyPatch(typeof(DamageOverTime), "TakeDamageOverTime")]
    internal static class PoisonDotSchedulerPatch
    {
        // object[] __args rather than a typed SoundEvent parameter: Sonigon is
        // not referenced by the csproj, and __args keeps the Prefix
        // signature-agnostic anyway (learning #83).
        private static bool Prefix(DamageOverTime __instance, Vector2 damage,
                                   float time, float interval, Color color,
                                   Player damagingPlayer, bool lethal,
                                   HealthHandler.DamageSource damageSource, object[] __args)
        {
            try
            {
                // 1. Ex-DeadPlayerDotPatch. Unity refuses a StartCoroutine on an
                //    inactive GameObject anyway, so this only removes log noise —
                //    and SetActive(false) rides RPCA_Die, an All-RPC, so every
                //    client agrees on it.
                if (__instance == null || !__instance.gameObject.activeInHierarchy) return false;

                if (time <= 0f || interval <= 0f) return true;

                var view = __instance.GetComponent<PhotonView>();
                var data = __instance.GetComponent<CharacterData>();
                if (view == null || data == null) return true;

                // ─────────────────────────────────────────────────────────────
                // THE BRANCH BELOW IS A PURE FUNCTION OF cap(V) AND MUST STAY
                // THAT WAY. Do not add a roster check, a room check, a "is
                // everyone updated" check, or anything else that different
                // clients can evaluate differently — that is exactly the
                // split-brain that kept the previous version switched off.
                // Whether the VICTIM honours its own block is decided inside
                // AuthoritativeDot (HonorBlock), where only the victim reads it.
                // ─────────────────────────────────────────────────────────────
                // Returning true hands the whole call back to vanilla, INCLUDING its
                // own tick audio — so nothing above this line may have started ours.
                if (!PoisonSync.CapableVictim(view)) return true;   // vanilla + PoisonGhostPatch

                // Tick AUDIO is local and unauthoritative, so every client runs it
                // regardless of who commits the damage — same cadence and count as
                // vanilla, including for blocked ticks (vanilla plays the sound
                // before attempting the blockable damage). Started only now, on the
                // paths that return false and therefore suppress vanilla's own loop.
                object snd = (__args != null && __args.Length > 5) ? __args[5] : null;
                if (snd != null)
                    __instance.StartCoroutine(PoisonSync.ClaimContained(PoisonSync.LocalTickSound(
                        __instance, data, snd, PoisonSync.Quantise(damage.magnitude), time, interval), "sound"));

                // Hosted on the DamageOverTime component deliberately: vanilla's
                // RPCA_Die, RPCA_Die_Phoenix and Revive all call
                // dot.StopAllCoroutines(), so our streams inherit that cleanup.
                if (!view.IsMine)
                {
                    __instance.StartCoroutine(PoisonSync.ShadowDot(
                        __instance, data, view, damage, time, interval));
                    return false;
                }

                __instance.StartCoroutine(PoisonSync.ClaimContained(PoisonSync.AuthoritativeDot(
                    __instance, data, view, damage, time, interval, color,
                    damagingPlayer, lethal, (int)damageSource), "stream"));
                return false;
            }
            catch (Exception ex)
            {
                // A capable victim must NEVER silently end up with no damage at
                // all. Falling through to vanilla is the self-healing direction.
                // Fix pass 4 (M2): inside a claim's own start the fault is
                // counted on that claim's line instead of a line of its own.
                bool claims = false;
                try { claims = PoisonSync.ClaimStartFault("scheduler", ex); } catch { }
                if (!claims) Plugin.Log.LogError("[POISON-SYNC] scheduler failed, using vanilla: " + ex.Message);
                return true;
            }
        }

        [HarmonyCleanup]
        private static Exception Cleanup(System.Reflection.MethodBase original, Exception exception)
        {
            if (original != null) return exception;
            if (exception == null)
            {
                PoisonSync.PatchesLive = true;
                VanillaFixSupport.Cleanup("PoisonDotScheduler", null);
            }
            return exception;
        }
    }

    /// <summary>Bugs 406/407, EVIDENCE ONLY (C2, C3): per point, what THIS seat
    /// holds. Nothing here changes damage, health or timing -- it reads.
    ///
    /// C2: at every point end, one [HP-POINT-END] line with every player's
    /// health and max health as this seat holds them (player id and team, no
    /// account identity). Two seats' lines for the same point differing is the
    /// divergence the reports describe; equal lines rule it out for that point.
    ///
    /// C3: the Saw card deals its damage on each seat from that seat's own
    /// locally spawned saw (VanillaFixes.SawDeadTargetPatch's notes). Every
    /// Saw.Update is bracketed and the health each player LOST inside it is
    /// summed per point; at the point end one [SAW-POINT] line carries the
    /// sums (only when a saw dealt anything). A heal inside the bracket
    /// (lifesteal) is not netted against it: only drops are counted.</summary>
    internal static class PointEvidence
    {
        // Written by the Saw.Update bracket and read and cleared by the point-end
        // hook (seat evidence fix pass 4, F4): CappedMaps, so a new player id at
        // the cap is refused and counted (DrainOwn logs it) and every reset is
        // bounded by the cap. ROW_CAP is what one point-end record carries.
        private static readonly SeatEvidenceCore.CappedMap<int, float> _sawLost = new SeatEvidenceCore.CappedMap<int, float>(ROW_CAP);
        private static readonly SeatEvidenceCore.CappedMap<int, float> _before = new SeatEvidenceCore.CappedMap<int, float>(PLAYER_SCAN_CAP);
        private static int _sawFrames;
        private static int _point;
        /// <summary>Merge pass 6 (G1-L1): how many rounds this seat's spectator
        /// observer took (Spectator_ObserveNextRound_Patch counts each one it
        /// latched). Never reset; PointEndEvidencePatch compares it before and
        /// after one RPCA_NextRound call.</summary>
        internal static int ObservedRounds;

        internal static int Point { get { return _point; } }

        internal static void ResetForRoomExit()
        {
            Drain();                                // what the hooks captured, while the window is open
            HitEvidence.ResetForRoomExit(_point);   // item D: a game cut short still reports what arrived
            _sawLost.Clear(); _before.Clear(); _sawFrames = 0; _point = 0;
        }

        /// <summary>Item D's per-game flush when this point decided the game:
        /// under the FFA engine its own game-over latch, otherwise vanilla's
        /// round counts (HitEvidenceCore.GameDecided, merge pass 6, G1-L2).</summary>
        internal static void GameOverCheck(GM_ArmsRace gm)
        {
            try
            {
                if (gm != null && HitEvidenceCore.GameDecided(FfaMode.EngineActive(), FfaMode.GameOverFiredForEvidence,
                                                              gm.p1Rounds, gm.p2Rounds, gm.roundsToWinGame))
                    HitEvidence.GameEnd(_point);
            }
            catch { }
        }

        internal static void SawBefore()
        {
            try
            {
                _before.Clear();
                var pm = PlayerManager.instance;
                if (pm == null || pm.players == null) return;
                var ps = pm.players;
                for (int i = 0; i < ps.Count && i < PLAYER_SCAN_CAP; i++)
                {
                    var p = ps[i];
                    if (p != null && p.data != null) _before.Set(p.PlayerID, p.data.health);
                }
            }
            catch { }
        }

        internal static void SawAfter()
        {
            try
            {
                if (_before.Count == 0) return;
                var pm = PlayerManager.instance;
                if (pm == null || pm.players == null) return;
                bool any = false;
                var ps = pm.players;
                for (int i = 0; i < ps.Count && i < PLAYER_SCAN_CAP; i++)
                {
                    var p = ps[i];
                    if (p == null || p.data == null) continue;
                    float was;
                    if (!_before.TryGetValue(p.PlayerID, out was)) continue;
                    float lost = was - p.data.health;
                    if (lost <= 0f) continue;
                    float sum;
                    _sawLost.TryGetValue(p.PlayerID, out sum);
                    if (_sawLost.Set(p.PlayerID, sum + lost)) any = true;
                }
                if (any) _sawFrames++;
                _before.Clear();
            }
            catch { }
        }

        // One point end as the hook captured it (F4): preallocated slots, filled
        // with copies of numbers the game already holds; formatting and the log
        // write run in Drain, from Plugin's tick.
        private const int REC_CAP = 16, ROW_CAP = 16;
        // hook-path scans are hard-capped (seat evidence fix pass 2, F4); no room holds this many players
        private const int PLAYER_SCAN_CAP = 64;
        private sealed class Rec
        {
            internal int Point, Rows, Saws, SawFrames;
            internal bool Spectator;
            internal readonly int[] Id = new int[ROW_CAP], Team = new int[ROW_CAP], SawId = new int[ROW_CAP];
            internal readonly float[] Hp = new float[ROW_CAP], Max = new float[ROW_CAP], SawLost = new float[ROW_CAP];
            internal readonly bool[] Dead = new bool[ROW_CAP];
        }
        private static readonly Rec[] _recs = NewRecs();
        private static int _recCount, _recDropped;

        private static Rec[] NewRecs()
        {
            var r = new Rec[REC_CAP];
            for (int i = 0; i < REC_CAP; i++) r[i] = new Rec();
            return r;
        }

        /// <summary>The point-decided hook: captures only.</summary>
        internal static void PointEnd()
        {
            try
            {
                _point++;
                if (_recCount >= REC_CAP) _recDropped++;
                else
                {
                    var r = _recs[_recCount++];
                    r.Point = _point; r.Rows = 0; r.Saws = 0; r.SawFrames = _sawFrames;
                    r.Spectator = RoomActors.LocalIsSpectator;
                    var pm = PlayerManager.instance;
                    if (pm != null && pm.players != null)
                        for (int k = 0; k < pm.players.Count && r.Rows < ROW_CAP && k < PLAYER_SCAN_CAP; k++)
                        {
                            var p = pm.players[k];
                            if (p == null || p.data == null) continue;
                            int i = r.Rows++;
                            r.Id[i] = p.PlayerID; r.Team[i] = p.TeamID; r.Hp[i] = p.data.health;
                            r.Max[i] = p.data.MaxHealth; r.Dead[i] = p.data.dead;
                        }
                    var e = _sawLost.GetEnumerator();
                    for (; r.Saws < ROW_CAP && e.MoveNext(); )
                    {
                        var kv = e.Current;
                        r.SawId[r.Saws] = kv.Key; r.SawLost[r.Saws] = kv.Value; r.Saws++;
                    }
                }
                _sawLost.Clear(); _sawFrames = 0;
                HitEvidence.PointEnd(_point);
                PoisonSync.ReportUnansweredSilences();
            }
            catch { }
        }

        /// <summary>From Plugin's tick, ABOVE its modDisabled return and before
        /// GameStateWatcher's tick (so a game's last push counts reach seat
        /// evidence before its record is captured), from the quit hook, and
        /// from the room-exit reset: every captured point end's lines, then
        /// item D's, then the late-verdict lines.</summary>
        internal static void Drain()
        {
            try { DrainOwn(); } catch { }
            try { HitEvidence.Drain(); } catch { }
            try { PoisonSync.DrainLateSilences(); } catch { }
        }

        private static void DrainOwn()
        {
            var inv = System.Globalization.CultureInfo.InvariantCulture;
            int n = _recCount;
            _recCount = 0;
            for (int k = 0; k < n; k++)
            {
                var r = _recs[k];
                try
                {
                    var sb = new System.Text.StringBuilder();
                    for (int i = 0; i < r.Rows; i++)
                        sb.Append(" p").Append(r.Id[i]).Append("(team ").Append(r.Team[i]).Append(")=")
                          .Append(r.Hp[i].ToString("0.00", inv)).Append('/')
                          .Append(r.Max[i].ToString("0.00", inv))
                          .Append(r.Dead[i] ? " dead" : "");
                    Plugin.Log.LogInfo("[HP-POINT-END] point=" + r.Point + " spectator=" + (r.Spectator ? 1 : 0) + sb);
                    if (r.Saws > 0)
                    {
                        var s = new System.Text.StringBuilder();
                        for (int i = 0; i < r.Saws; i++)
                            s.Append(" p").Append(r.SawId[i]).Append('=').Append(r.SawLost[i].ToString("0.00", inv));
                        Plugin.Log.LogInfo("[SAW-POINT] point=" + r.Point + " frames=" + r.SawFrames + " lost" + s);
                    }
                }
                catch { }
            }
            if (_recDropped > 0)
            {
                int d = _recDropped; _recDropped = 0;
                Plugin.Log.LogWarning("[HP-POINT-END] " + d + " point ends not logged: every slot was waiting");
            }
            int refused = _sawLost.TakeRefused() + _before.TakeRefused();
            if (refused > 0)
                Plugin.Log.LogWarning("[SAW-POINT] " + refused + " player id(s) not kept: the saw maps hold " + ROW_CAP + " / " + PLAYER_SCAN_CAP);
        }
    }

    /// <summary>C3's bracket: the health each player loses inside one
    /// Saw.Update on this seat. A prefix and a finalizer (which runs whether or
    /// not the update threw, and rethrows what it was given), neither of which
    /// changes anything.</summary>
    [HarmonyPatch(typeof(Saw), "Update")]
    internal static class SawPointEvidencePatch
    {
        [HarmonyPrefix]
        private static void Before() { try { PointEvidence.SawBefore(); } catch { } }

        [HarmonyFinalizer]
        private static Exception After(Exception __exception)
        {
            try { PointEvidence.SawAfter(); } catch { }
            return __exception;
        }
    }

    /// <summary>C2's trigger: the point-decided broadcast, which runs in every
    /// mode (FFA's prefix replaces the body, postfixes still run). Only a call
    /// that took a point ends the evidence point (merge pass 6, G1-L1): the
    /// prefix reads vanilla's isTransitioning, the spectator observer's count
    /// of rounds taken and FfaMode's count of points taken before any other
    /// prefix runs, and the postfix hands those and the counts after the call
    /// to HitEvidenceCore.PointTaken. A duplicate broadcast (vanilla's
    /// isTransitioning guard, the spectator latch, FfaMode's own gate) or one
    /// FfaLateEntry refused ends nothing.</summary>
    [HarmonyPatch(typeof(GM_ArmsRace), "RPCA_NextRound", new Type[] { typeof(int), typeof(int), typeof(int), typeof(int), typeof(int), typeof(int) })]
    internal static class PointEndEvidencePatch
    {
        internal struct Before { internal bool Transitioning; internal int FfaTaken, Observed; }

        // Above Priority.First: the spectator observer prefix (Priority.First)
        // moves the count this reads, so this must read it first.
        [HarmonyPrefix]
        [HarmonyPriority(Priority.First + 1)]
        private static void Snap(GM_ArmsRace __instance, out Before __state)
        {
            __state = default(Before);
            try { __state.Transitioning = __instance.isTransitioning; } catch { }
            try { __state.Observed = PointEvidence.ObservedRounds; } catch { }
            try { __state.FfaTaken = FfaMode.NextRoundsTaken; } catch { }
        }

        [HarmonyPostfix]
        private static void After(GM_ArmsRace __instance, Before __state, bool __runOriginal)
        {
            bool taken = false;
            try
            {
                taken = HitEvidenceCore.PointTaken(__runOriginal, __state.Transitioning,
                    __state.FfaTaken, FfaMode.NextRoundsTaken,
                    __state.Observed, PointEvidence.ObservedRounds);
            }
            catch { }
            if (!taken) return;
            try { PointEvidence.PointEnd(); } catch { }
            try { PointEvidence.GameOverCheck(__instance); } catch { }
        }
    }

    /// <summary>Bug 472: every machine sets verdict 0 at game start, so the
    /// first point is vanilla; the first point boundary carries the next
    /// verdict. If this class does not attach, the machine never stages the
    /// capability (VerdictPatchesLive), so every room it is in stays on 0.</summary>
    [HarmonyPatch(typeof(GM_ArmsRace), "DoStartGame")]
    internal static class PoisonWholeRoomStartPatch
    {
        [HarmonyPrefix]
        private static void Before()
        {
            HookGuard.Run(() => PoisonSync.ResetAtGameStart());
        }

        [HarmonyCleanup]
        private static Exception Cleanup(System.Reflection.MethodBase original, Exception exception)
        {
            if (original != null) return exception;
            if (exception == null) PoisonSync.StartLive = true;
            return VanillaFixSupport.Cleanup("PoisonWholeRoomStart", exception);
        }
    }

    /// <summary>Bug 472: the verdict rides the point boundary. On PUN's one
    /// RPC send funnel (every PhotonView.RPC overload reaches it), a machine
    /// about to send RPCA_NextRound first sends its verdict, so every
    /// receiver holds it before the boundary call. Never refuses the call.
    /// If this class does not attach, the machine never stages the
    /// capability (VerdictPatchesLive).</summary>
    [HarmonyPatch]
    internal static class PoisonVerdictSendPatch
    {
        private static MethodBase TargetMethod()
        {
            var m = AccessTools.Method(typeof(PhotonNetwork), "RPC", new[] {
                typeof(PhotonView), typeof(string), typeof(RpcTarget), typeof(Photon.Realtime.Player),
                typeof(bool), typeof(object[]) });
            if (m == null) throw new Exception("PhotonNetwork.RPC funnel not found - the poison verdict cannot ride the boundary");
            return m;
        }

        [HarmonyPrefix]
        private static void Prefix(string __1)
        {
            HookGuard.Run(() => { if (__1 == "RPCA_NextRound" || PoisonSync.IsFirstPointCallIn(__1)) PoisonSync.SendVerdictBeforeBoundary(); });
        }

        [HarmonyCleanup]
        private static Exception Cleanup(MethodBase original, Exception exception)
        {
            if (original != null) return exception;
            if (exception == null) PoisonSync.VerdictSendLive = true;
            return VanillaFixSupport.Cleanup("PoisonVerdictSend", exception);
        }
    }

    /// <summary>Bug 472: the first point's carrier (PoisonSync.IsFirstPointCallIn).
    /// A postfix, so FfaLate_CallInHold_Patch's refusing prefix cannot skip
    /// it; the RPC's own body moves no player before it returns into this
    /// postfix (the move is a coroutine that holds them unsimulated).</summary>
    [HarmonyPatch(typeof(MapManager), "RPCA_CallInNewMapAndMovePlayers")]
    internal static class PoisonFirstPointPatch
    {
        [HarmonyPostfix]
        private static void After(MapManager __instance)
        {
            HookGuard.Run(() => PoisonSync.NoteFirstCallIn(__instance));
        }

        [HarmonyCleanup]
        private static Exception Cleanup(MethodBase original, Exception exception)
        {
            if (original != null) return exception;
            if (exception == null) PoisonSync.FirstPointLive = true;
            return VanillaFixSupport.Cleanup("PoisonFirstPoint", exception);
        }
    }

    /// <summary>Convergence v3: the room-common point boundary, on the same
    /// point-decided broadcast. A class of its own, apart from
    /// PointEndEvidencePatch: an evidence hook's code is held to the seat
    /// evidence bound (it writes no log line and loops only under a cap), and
    /// the v3 fence it calls is not evidence code. It reads the executing RPC's
    /// send stamp (PoisonRpcStampPatch), the room state and its own ledger,
    /// none of which PointEndEvidencePatch's postfix writes, so the order of
    /// the two postfixes does not change its input.</summary>
    [HarmonyPatch(typeof(GM_ArmsRace), "RPCA_NextRound", new Type[] { typeof(int), typeof(int), typeof(int), typeof(int), typeof(int), typeof(int) })]
    internal static class PoisonPointBoundaryPatch
    {
        [HarmonyPostfix]
        private static void After(GM_ArmsRace __instance)
        {
            HookGuard.Run(() => PoisonSync.NotePointBoundary(__instance));   // v3: the room-common boundary stamp
        }

        /// <summary>H2: RPCA_NextRound (or a postfix after it) threw, so the
        /// postfix above may not have recorded this seat's point fence: every
        /// held v3 record retires and no v3 record is created again in the
        /// room. Returns the exception it was given.</summary>
        [HarmonyFinalizer]
        private static Exception Threw(Exception __exception)
        {
            HookGuard.Run(() => { if (__exception != null) PoisonSync.FenceNotRecorded("point-over threw"); });
            return __exception;
        }

        /// <summary>#83: v3 uses the point fence only while this class attached
        /// (PoisonSync.V3PatchesLive).</summary>
        [HarmonyCleanup]
        private static Exception Cleanup(MethodBase original, Exception exception)
        {
            if (original != null) return exception;
            if (exception == null) PoisonSync.PointBoundaryLive = true;
            return exception;
        }
    }

    /// <summary>Convergence v3 (A1): the view id and PUN send stamp of the RPC
    /// this seat is executing. PUN writes the sender's ServerTimestamp into
    /// every RPC (key 2) and an RpcTarget.All sender executes that same
    /// hashtable locally, so a boundary RPC carries one stamp on every seat.
    /// The prefix records, the finalizer restores the enclosing value (RPCs
    /// nest); neither changes the call.</summary>
    [HarmonyPatch]
    internal static class PoisonRpcStampPatch
    {
        private struct Frame { internal bool Has; internal int View; internal int Ts; internal int Sender; }
        private static Frame _cur;

        /// <summary>The executing RPC's send stamp, only when that RPC targets
        /// this view (so a direct call nested in another RPC never borrows
        /// that RPC's stamp).</summary>
        internal static bool TryFor(int viewId, out int ts)
        {
            ts = _cur.Ts;
            return _cur.Has && _cur.View == viewId;
        }

        /// <summary>Bug 472: the actor that sent the executing RPC, only when
        /// that RPC targets this view; -1 otherwise.</summary>
        internal static bool TrySenderFor(int viewId, out int sender)
        {
            sender = _cur.Has && _cur.View == viewId ? _cur.Sender : -1;
            return sender >= 0;
        }

        private static MethodBase TargetMethod()
        {
            var m = AccessTools.Method(typeof(PhotonNetwork), "ExecuteRpc",
                new[] { typeof(ExitGames.Client.Photon.Hashtable), typeof(Photon.Realtime.Player) });
            if (m == null) throw new Exception("PhotonNetwork.ExecuteRpc(Hashtable, Player) not found - poison v3 has no boundary stamp");
            return m;
        }

        [HarmonyPrefix]
        private static void Prefix(ExitGames.Client.Photon.Hashtable __0, Photon.Realtime.Player __1, out Frame __state)
        {
            __state = _cur;
            var f = new Frame();
            try
            {
                object v, t;
                if (__0 != null && __0.TryGetValue((byte)0, out v) && v is int
                    && __0.TryGetValue((byte)2, out t) && t is int)
                { f.Has = true; f.View = (int)v; f.Ts = (int)t; f.Sender = __1 != null ? __1.ActorNumber : -1; }
            }
            catch { }
            _cur = f;
        }

        [HarmonyFinalizer]
        private static Exception Finalizer(Frame __state, Exception __exception)
        {
            _cur = __state;
            return __exception;
        }

        [HarmonyCleanup]
        private static Exception Cleanup(MethodBase original, Exception exception)
        {
            if (original != null) return exception;
            if (exception == null) PoisonSync.RpcStampLive = true;
            return exception;
        }
    }

    /// <summary>Convergence v3 (A1): a Phoenix death is a boundary for its
    /// view. Both steps contain their own faults (V4 B7): the lookup and the
    /// flush can never replace RPCA_Die_Phoenix's own completion.</summary>
    [HarmonyPatch(typeof(HealthHandler), "RPCA_Die_Phoenix")]
    internal static class PoisonPhoenixBoundaryPatch
    {
        [HarmonyPostfix]
        private static void After(HealthHandler __instance)
        {
            HookGuard.Run(() => PoisonSync.NotePhoenixBoundary(__instance));
            HookGuard.Run(() =>
            {
                var v = __instance != null ? __instance.GetComponent<PhotonView>() : null;
                if (v != null) PoisonSync.FlushOpenV3(v.ViewID);   // the method stopped this view's streams
            });
        }

        /// <summary>H2: RPCA_Die_Phoenix (or a postfix after it) threw, so the
        /// postfix above may not have recorded the view's boundary: the view's
        /// v3 state retires. Returns the exception it was given.</summary>
        [HarmonyFinalizer]
        private static Exception Threw(HealthHandler __instance, Exception __exception)
        {
            HookGuard.Run(() => { if (__exception != null) PoisonSync.FenceNotRecorded("Phoenix threw", __instance); });
            return __exception;
        }

        [HarmonyCleanup]
        private static Exception Cleanup(MethodBase original, Exception exception)
        {
            if (original != null) return exception;
            if (exception == null) PoisonSync.PhoenixBoundaryLive = true;
            return exception;
        }
    }

    /// <summary>Convergence v3 (A1): RPCA_Die stops the view's damage-over-time
    /// coroutines (HealthHandler.cs:377) before any stream reaches its own
    /// exit, so the victim's seat sends those streams' catch-up here.</summary>
    [HarmonyPatch(typeof(HealthHandler), "RPCA_Die")]
    internal static class PoisonDeathFlushPatch
    {
        [HarmonyPostfix]
        private static void After(HealthHandler __instance)
        {
            HookGuard.Run(() =>
            {
                var v = __instance != null ? __instance.GetComponent<PhotonView>() : null;
                if (v != null) PoisonSync.FlushOpenV3(v.ViewID);
            });
        }

        [HarmonyCleanup]
        private static Exception Cleanup(MethodBase original, Exception exception)
        {
            if (original != null) return exception;
            if (exception == null) PoisonSync.DeathFlushLive = true;
            return exception;
        }
    }

    /// <summary>Convergence v3 (A9): brackets ProjectileHit.Hit so the poison
    /// arm below knows whether THIS call runs the hit locally without
    /// broadcasting it (view.IsMine and sendCollisions false, the field
    /// ProjectileHit.cs:187 reads; nothing in :146-186 writes it). Records
    /// only; the finalizer pops and returns the exception it was given.</summary>
    [HarmonyPatch(typeof(ProjectileHit), "Hit")]
    internal static class PoisonHitBracketPatch
    {
        [HarmonyPrefix]
        private static void Prefix(ProjectileHit __instance) { HookGuard.Run(() => PoisonSync.HitEnter(__instance)); }

        [HarmonyFinalizer]
        private static Exception Finalizer(ProjectileHit __instance, Exception __exception)
        {
            HookGuard.Run(() => PoisonSync.HitExit(__instance));
            return __exception;
        }

        [HarmonyCleanup]
        private static Exception Cleanup(MethodBase original, Exception exception)
        {
            if (original != null) return exception;
            if (exception == null) PoisonSync.HitBracketLive = true;
            return exception;
        }
    }

    /// <summary>Convergence v3 (A5, A9, V4 B7): the poison effect's own
    /// entry. The claim is raised only here, so only from an actually entered
    /// RayHitPoison.DoHitEffect; the victim seat's shared TryStart is taken
    /// here too. Returning false skips this one poison effect, and only when
    /// TryStart refused it or a fault came before that decision with a claim
    /// already started in this room (PrefixFaultDecision). PoisonEffectEnter
    /// runs under HookGuard.Prefix, so no later fault reverses either.</summary>
    [HarmonyPatch(typeof(RayHitPoison), "DoHitEffect")]
    internal static class PoisonArmPatch
    {
        [HarmonyPrefix]
        private static bool Prefix(RayHitPoison __instance, HitInfo hit, out int __state)
        {
            __state = 0;
            try { return PoisonSync.PoisonEffectEnter(__instance, hit, out __state); }
            catch (Exception ex) { return PoisonSync.PrefixFaultDecision(ex); }
        }

        [HarmonyFinalizer]
        private static Exception Finalizer(int __state, Exception __exception)
        {
            HookGuard.Run(() => PoisonSync.PoisonEffectExit(__state));
            return __exception;
        }

        [HarmonyCleanup]
        private static Exception Cleanup(MethodBase original, Exception exception)
        {
            if (original != null) return exception;
            if (exception == null) PoisonSync.PoisonArmLive = true;
            return exception;
        }
    }
}
