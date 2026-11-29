"""Throwing-collector harness (seat evidence contract V2, B1 / design report H1).

Copies every evidence hook class VERBATIM out of the shipped plugin files into
work/Hooks.g.cs, compiles it against Stubs.cs (every collector throws) and runs
one case per hook. Then plants mutants into COPIES of the generated text (the
tracked files are never written) and requires each mutant's target hook to
FAIL and its control hook to PASS. Also checks that every call into
SeatEvidence from another plugin file sits inside a try block, with a negative
control. Before any build, the two static checks by class (class_checks.py,
beside this file) must hold: every mutant edit applies EXACTLY ONCE inside its
named member, and Stubs.cs stands in every member and type the copied hook
classes reach; each check is proved on a planted positive in the same run.
Exit 0 only when everything holds.

    python tools/tests/seat-evidence-hooks/run_hooks.py
"""
import hashlib
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import class_checks  # noqa: E402  (beside this file: the two static checks by class)

REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
PLUGIN = os.path.join(REPO, "plugin")
PROJ = os.path.join(HERE, "HookTests.csproj")
WORK = os.path.join(HERE, "work")
SOURCES = ["HitEvidence.cs", "SeatEvidence.cs", "PoisonSync.cs"]

# Every evidence hook the build ships. A hook added or removed without this
# list changing fails the run.
EXPECTED = sorted([
    "HitEvidence_ExecuteRpcPatch", "HitEvidence_DamagePatch", "HitEvidence_ForcePatch", "HitEvidence_DotPatch",
    "HitEvidence_BlockPatch", "HitEvidence_SpawnAmmoPatch", "HitEvidence_SpawnNoAmmoPatch",
    "HitEvidence_SpawnSeparatePatch", "HitEvidence_ImpactPatch", "HitEvidence_StartGamePatch",
    "HitEvidence_FfaDoStartGamePatch",
    "SeatEvidence_RpcSendPatch", "SeatEvidence_DoBlockPatch", "SeatEvidence_TryBlockMePatch",
    "SawPointEvidencePatch", "PointEndEvidencePatch",
])

HEADER = ("using System;\nusing System.Reflection;\nusing HarmonyLib;\nusing Photon.Pun;\nusing UnityEngine;\n\n"
          "namespace CompetitiveRounds\n{\n")

DOBLOCK = ("SeatEvidence_DoBlockPatch\n    {\n        [HarmonyFinalizer]\n        private static Exception Finalizer(Block __instance, Exception __exception)\n"
           "        {\n            ")
TRYBLOCKME = ("SeatEvidence_TryBlockMePatch\n    {\n        [HarmonyFinalizer]\n        private static Exception Finalizer(Block __instance, Exception __exception)\n"
              "        {\n            ")
UNKEYED = "try { SeatEvidence.UnkeyedReset(__instance); } catch { }"

# (name, old, new, target, control); old must occur EXACTLY ONCE inside the target hook's class in Hooks.g.cs:
# the member of every hook mutant's edit is hook_member(target), applied by class_checks.apply_edits
MUTANTS = [
    ("rpc_prefix_unwrapped", "try { depth = SeatEvidence.EnterRpc(__0, __1); } catch { }", "depth = SeatEvidence.EnterRpc(__0, __1);",
     "HitEvidence_ExecuteRpcPatch", "HitEvidence_DamagePatch"),
    ("rpc_finalizer_no_restore", "HitEvidence.RpcSender = (int)(uint)(__state & 0xFFFFFFFFL);", "",
     "HitEvidence_ExecuteRpcPatch", "HitEvidence_DamagePatch"),
    ("damage_prefix_unwrapped", "try { __state = SeatEvidence.DamageGate(__instance, damage != Vector2.zero); } catch { }",
     "__state = SeatEvidence.DamageGate(__instance, damage != Vector2.zero);", "HitEvidence_DamagePatch", "HitEvidence_ForcePatch"),
    ("damage_finalizer_unwrapped", "try { SeatEvidence.DamageArrived(__instance, __state, __exception == null); } catch { }",
     "SeatEvidence.DamageArrived(__instance, __state, __exception == null);", "HitEvidence_DamagePatch", "HitEvidence_ForcePatch"),
    ("force_unwrapped", "try { HitEvidence.NoteForce(__instance, force); } catch { }", "HitEvidence.NoteForce(__instance, force);",
     "HitEvidence_ForcePatch", "HitEvidence_DotPatch"),
    ("force_calls_nothing", "try { HitEvidence.NoteForce(__instance, force); } catch { }", "",
     "HitEvidence_ForcePatch", "HitEvidence_DotPatch"),
    ("dot_unwrapped", "try { HitEvidence.NoteDot(__instance, damage, damagingPlayer, healthRemoval); } catch { }",
     "HitEvidence.NoteDot(__instance, damage, damagingPlayer, healthRemoval);", "HitEvidence_DotPatch", "HitEvidence_ForcePatch"),
    ("block_prefix_unwrapped", "try { __state = SeatEvidence.BlockEnter(__instance, __0, __2, __4); } catch { }",
     "__state = SeatEvidence.BlockEnter(__instance, __0, __2, __4);", "HitEvidence_BlockPatch", "HitEvidence_ImpactPatch"),
    ("block_finalizer_unwrapped", "try { SeatEvidence.BlockExit(__state); } catch { }", "SeatEvidence.BlockExit(__state);",
     "HitEvidence_BlockPatch", "HitEvidence_ImpactPatch"),
    ("spawn_ammo_unwrapped", "try { SeatEvidence.ShotArrived(__instance, 0); } catch { }", "SeatEvidence.ShotArrived(__instance, 0);",
     "HitEvidence_SpawnAmmoPatch", "HitEvidence_SpawnNoAmmoPatch"),
    ("spawn_noammo_unwrapped", "try { SeatEvidence.ShotArrived(__instance, 1); } catch { }", "SeatEvidence.ShotArrived(__instance, 1);",
     "HitEvidence_SpawnNoAmmoPatch", "HitEvidence_SpawnAmmoPatch"),
    ("spawn_separate_unwrapped", "try { HitEvidence.NoteSpawn(__instance, 2); } catch { }", "HitEvidence.NoteSpawn(__instance, 2);",
     "HitEvidence_SpawnSeparatePatch", "HitEvidence_SpawnAmmoPatch"),
    ("impact_prefix_unwrapped", "try { frame = SeatEvidence.HitEnter(__instance, pid, __3, __5); } catch { }",
     "frame = SeatEvidence.HitEnter(__instance, pid, __3, __5);", "HitEvidence_ImpactPatch", "HitEvidence_BlockPatch"),
    ("impact_finalizer_unwrapped", "try { SeatEvidence.HitExit((int)(__state >> 32)); } catch { }", "SeatEvidence.HitExit((int)(__state >> 32));",
     "HitEvidence_ImpactPatch", "HitEvidence_BlockPatch"),
    ("startgame_unwrapped", "try { HitEvidence.GameEnd(PointEvidence.Point); } catch { }", "HitEvidence.GameEnd(PointEvidence.Point);",
     "HitEvidence_StartGamePatch", "PointEndEvidencePatch"),
    ("startgame_swallows", "try { HitEvidence.GameEnd(PointEvidence.Point); } catch { }\n            return __exception;",
     "try { HitEvidence.GameEnd(PointEvidence.Point); } catch { }\n            return null;", "HitEvidence_StartGamePatch", "PointEndEvidencePatch"),
    ("rpcsend_unwrapped", "try { SeatEvidence.BlockSent(__0, __1, __2); } catch { }", "SeatEvidence.BlockSent(__0, __1, __2);",
     "SeatEvidence_RpcSendPatch", "SeatEvidence_DoBlockPatch"),
    ("doblock_unwrapped", DOBLOCK + UNKEYED, DOBLOCK + "SeatEvidence.UnkeyedReset(__instance);",
     "SeatEvidence_DoBlockPatch", "SeatEvidence_TryBlockMePatch"),
    ("tryblockme_unwrapped", TRYBLOCKME + UNKEYED, TRYBLOCKME + "SeatEvidence.UnkeyedReset(__instance);",
     "SeatEvidence_TryBlockMePatch", "SeatEvidence_DoBlockPatch"),
    ("saw_prefix_skips", "private static void Before() { try { PointEvidence.SawBefore(); } catch { } }",
     "private static bool Before() { try { PointEvidence.SawBefore(); } catch { } return false; }", "SawPointEvidencePatch", "PointEndEvidencePatch"),
    ("saw_finalizer_unwrapped", "try { PointEvidence.SawAfter(); } catch { }", "PointEvidence.SawAfter();",
     "SawPointEvidencePatch", "PointEndEvidencePatch"),
    ("pointend_unwrapped", "try { PointEvidence.GameOverCheck(__instance); } catch { }", "PointEvidence.GameOverCheck(__instance);",
     "PointEndEvidencePatch", "SawPointEvidencePatch"),
    # merge pass 6 (G1-L1, G1-L2): the point-end prefix and the FFA game-start flush
    ("pointend_prefix_skips", "private static void Snap(GM_ArmsRace __instance, out Before __state)",
     "private static bool Snap(GM_ArmsRace __instance, out Before __state) { SnapBody(__instance, out __state); return false; }\n"
     "        private static void SnapBody(GM_ArmsRace __instance, out Before __state)",
     "PointEndEvidencePatch", "SawPointEvidencePatch"),
    ("ffa_dostart_unwrapped", "try { if (FfaMode.EngineActive()) HitEvidence.GameEnd(PointEvidence.Point); } catch { }",
     "if (FfaMode.EngineActive()) HitEvidence.GameEnd(PointEvidence.Point);", "HitEvidence_FfaDoStartGamePatch", "HitEvidence_StartGamePatch"),
    ("ffa_dostart_swallows", "try { if (FfaMode.EngineActive()) HitEvidence.GameEnd(PointEvidence.Point); } catch { }\n            return __exception;",
     "try { if (FfaMode.EngineActive()) HitEvidence.GameEnd(PointEvidence.Point); } catch { }\n            return null;",
     "HitEvidence_FfaDoStartGamePatch", "HitEvidence_StartGamePatch"),
]


BOUND_SOURCES = ["HitEvidence.cs", "SeatEvidence.cs", "PoisonSync.cs", "CardDrawEvidence.cs", "SeatEvidenceCore.cs",
                 "CardDrawEvidenceCore.cs"]

# The bound check must reach these (or it proves nothing).
BOUND_REQUIRED = ["HitEvidence.PointEnd", "HitEvidence.GameEnd", "HitEvidence.NoteDamage", "PointEvidence.PointEnd",
                  "PoisonSync.ReportUnansweredSilences", "SeatEvidence.Dispatch", "SeatEvidence.DamageGate",
                  "SeatEvidence.DamageArrived", "CardDrawEvidence.Dispatch", "CardDrawEvidence.C1",
                  "CardDrawEvidence.Push", "CardDrawEvidence.Fault", "CardDrawEvidence.FirstPhase", "SeatEvidence.Handover",
                  "SeatEvidenceCore.HitWindow.Block", "SeatEvidenceCore.HitWindow.Offer", "SeatEvidenceCore.Ordinals.Next",
                  # fix pass 4 (F4): the capped maps, a constructor and a receiver getter are walked
                  "SeatEvidenceCore.CappedMap.Set", "SeatEvidenceCore.CappedMap.Admit", "SeatEvidenceCore..ctor:CappedMap",
                  "SeatEvidenceCore.CappedMap.Count", "PointEvidence.SawAfter",
                  # fix pass 3: the walk crosses into the rest of the plugin (methods and property getters)
                  "FfaCardSequence.DrawIndexOf", "VanillaCardSequence.SharedSlotsServed",
                  "NetworkReplicaDiagnostics.TryGetOpponentGameObs", "RoomActors.LocalIsSpectator"]

# fix pass 3 (F4, transitive): (name, [(file, member, old, new), ...], method the check must flag); old occurs
# EXACTLY ONCE inside member, the declaration text of the method, field or class that holds it (class_checks)
BOUND_MULTI = [
    # the room predicate back in the phase hook: its scan is three calls down, in another file
    ("gate_scan_in_hook", [("CardDrawEvidence.cs",
                            "internal static void PhaseStarted(",
                            "if (!_gateOk || !string.Equals(_gateRoom, RoomName(), StringComparison.Ordinal)) { Skipped(); return; }",
                            "if (!GateRoom()) return;")], "RoomActors.ActiveFighters"),
    # the reflected build lookup back in either dispatch
    ("card_build_lookup_at_dispatch", [("CardDrawEvidence.cs", "internal static void Dispatch(", "e.Keep = rankedNow || CardDrawEvidenceTestGate.On;",
                                        "e.Keep = rankedNow || CardDrawEvidenceTestGate.On; PeerBuild.BuildValue();")],
     "PeerBuild.BuildValue"),
    ("seat_build_lookup_at_dispatch", [("SeatEvidence.cs", "internal static void Dispatch(", "_captures.Add(cap);", "PeerBuild.BuildValue(); _captures.Add(cap);")],
     "PeerBuild.BuildValue"),
    # an uncapped loop two calls below a hook-reached method, in a file the hooks never name
    ("uncapped_two_down", [("CardDrawEvidence.cs", "private static void C4(", "_hookPhase = false;\n            var e = Push(EV_DONE);",
                            "_hookPhase = false;\n            RoomActors.ProbeOuter();\n            var e = Push(EV_DONE);"),
                           ("RoomActors.cs", "internal static bool LocalIsSpectator", "        internal static bool LocalIsSpectator",
                            "        internal static void ProbeOuter() { ProbeInner(); }\n"
                            "        private static void ProbeInner() { int n = 0; while (n < 3) n++; }\n"
                            "        internal static bool LocalIsSpectator")], "RoomActors.ProbeInner"),
    # the dispatch's diagnostics read loses its cap; the anchor carries the scan's own enumerator line, because the
    # same capped loop also stands in SnapshotRemoteStreams (168c8cdc)
    ("diag_scan_uncapped", [("NetworkReplicaDiagnostics.cs",
                             "internal static bool TryGetOpponentGameObs(",
                             "using (var en = Actors.Values.GetEnumerator())\n                {\n"
                             "                    for (int i = 0; i < ACTOR_SCAN_CAP && en.MoveNext(); i++)",
                             "using (var en = Actors.Values.GetEnumerator())\n                {\n"
                             "                    while (en.MoveNext())")], "NetworkReplicaDiagnostics.TryGetOpponentGameObs"),
    # fix pass 4 (F4): the walk follows a receiver's property getter; an uncapped insert planted there is flagged
    ("getter_uncapped_insert", [("SeatEvidenceCore.cs", "internal int Count", "internal int Count { get { return _d.Count; } }",
                                 "internal int Count { get { return _d.Count; } }\n"
                                 "            private readonly List<int> _probe = new List<int>();\n"
                                 "            internal int Probe { get { _probe.Add(1); return 0; } }"),
                                ("HitEvidence.cs", "private static HitEvidenceCore.PointTally P(", "if (!_point.Admit(actor)) return null;",
                                 "if (!_point.Admit(actor) || _point.Probe < 0) return null;")],
     "SeatEvidenceCore.CappedMap.Probe"),
    # ... and a constructor a hook-reached "new" runs
    ("ctor_uncapped_insert", [("SeatEvidenceCore.cs", "internal CappedMap(", "_d = new Dictionary<TKey, TValue>(Cap);",
                               "_d = new Dictionary<TKey, TValue>(Cap); _probe.Add(cap);"),
                              ("SeatEvidenceCore.cs", "internal int Count", "internal int Count { get { return _d.Count; } }",
                               "internal int Count { get { return _d.Count; } }\n"
                               "            private readonly List<int> _probe = new List<int>();")],
     "SeatEvidenceCore..ctor:CappedMap"),
    # a for header that names a cap while a count is the loop's actual limit
    ("for_names_cap_bounded_by_count", [("SeatEvidenceCore.cs",
                                         "internal List<long[]> Block(",
                                         "for (int i = 0; i < PENDING_CAP; i++)\n                {\n                    if (i >= n) break;",
                                         "for (int i = 0, c = PENDING_CAP; i < Pending.Count; i++)\n                {")],
     "SeatEvidenceCore.HitWindow.Block"),
    ("for_cap_in_a_disjunct", [("SeatEvidenceCore.cs", "internal List<long[]> Block(", "for (int i = 0; i < PENDING_CAP; i++)\n                {\n                    if (i >= n) break;",
                                "for (int i = 0; i < Pending.Count || i < PENDING_CAP; i++)\n                {\n                    if (i >= n) break;")],
     "SeatEvidenceCore.HitWindow.Block"),
    # the capped counter stepped back inside the body
    ("capped_loop_steps_back", [("SeatEvidenceCore.cs", "internal List<long[]> Block(", "else Pending[kept++] = h;", "else { Pending[kept++] = h; i--; }")],
     "SeatEvidenceCore.HitWindow.Block"),
    # the cap guards themselves
    ("capped_map_set_unguarded", [("SeatEvidenceCore.cs",
                                   "internal bool Set(",
                                   "if (_d.Count >= Cap && !_d.ContainsKey(key)) { Refused++; return false; }\n", "")],
     "SeatEvidenceCore.CappedMap.Set"),
    ("ordinals_insert_before_evict", [("SeatEvidenceCore.cs", "internal int Next(", "if (_seen.Count >= KEEP) _seen.Remove(_ring[_head]);\n", "")],
     "SeatEvidenceCore.Ordinals.Next"),
    # the four named carriers back on a raw Dictionary
    ("point_raw_dictionary", [("HitEvidence.cs",
                               "private static SeatEvidenceCore.CappedMap<int, HitEvidenceCore.PointTally> _point",
                               "private static SeatEvidenceCore.CappedMap<int, HitEvidenceCore.PointTally> _point = new SeatEvidenceCore.CappedMap<int, HitEvidenceCore.PointTally>(ACTOR_KEY_CAP);",
                               "private static Dictionary<int, HitEvidenceCore.PointTally> _point = new Dictionary<int, HitEvidenceCore.PointTally>();"),
                              ("HitEvidence.cs", "private static HitEvidenceCore.PointTally P(", "_point.Set(actor, t);", "_point[actor] = t;")], "HitEvidence.P"),
    ("game_raw_dictionary", [("HitEvidence.cs",
                              "private static SeatEvidenceCore.CappedMap<int, HitEvidenceCore.GameTally> _game",
                              "private static SeatEvidenceCore.CappedMap<int, HitEvidenceCore.GameTally> _game = new SeatEvidenceCore.CappedMap<int, HitEvidenceCore.GameTally>(ACTOR_KEY_CAP);",
                              "private static Dictionary<int, HitEvidenceCore.GameTally> _game = new Dictionary<int, HitEvidenceCore.GameTally>();"),
                             ("HitEvidence.cs", "private static HitEvidenceCore.GameTally G(", "_game.Set(actor, t);", "_game[actor] = t;")], "HitEvidence.G"),
    ("silence_raw_dictionary", [("PoisonSync.cs",
                                 "private static readonly SeatEvidenceCore.CappedMap<int, SilenceRec> _silence",
                                 "private static readonly SeatEvidenceCore.CappedMap<int, SilenceRec> _silence = new SeatEvidenceCore.CappedMap<int, SilenceRec>(LATE_CAP);",
                                 "private static readonly Dictionary<int, SilenceRec> _silence = new Dictionary<int, SilenceRec>();"),
                                ("PoisonSync.cs", "private static void NoteSilence(", "_silence.Set(actor, new SilenceRec", "_silence[actor] = (new SilenceRec")],
     "PoisonSync.NoteSilence"),
    ("sawlost_raw_dictionary", [("PoisonSync.cs",
                                 "private static readonly SeatEvidenceCore.CappedMap<int, float> _sawLost",
                                 "private static readonly SeatEvidenceCore.CappedMap<int, float> _sawLost = new SeatEvidenceCore.CappedMap<int, float>(ROW_CAP);",
                                 "private static readonly Dictionary<int, float> _sawLost = new Dictionary<int, float>();"),
                                ("PoisonSync.cs", "internal static void SawAfter(", "if (_sawLost.Set(p.PlayerID, sum + lost)) any = true;",
                                 "_sawLost[p.PlayerID] = sum + lost; any = true;")], "PointEvidence.SawAfter"),
]

# (name, file, member, old, new, method the check must flag); old occurs EXACTLY ONCE inside member
BOUND_MUTANTS = [
    ("pointend_logs", "HitEvidence.cs", "internal static void PointEnd(", "else { _refusedPoint += _point.TakeRefused(); _point.Clear(); }",
     'else { _refusedPoint += _point.TakeRefused(); _point.Clear(); Plugin.Log.LogInfo("x"); }', "HitEvidence.PointEnd"),
    ("pointend_drains", "HitEvidence.cs", "internal static void PointEnd(", "else { _refusedPoint += _point.TakeRefused(); _point.Clear(); }",
     "else { _refusedPoint += _point.TakeRefused(); _point.Clear(); Drain(); }", "HitEvidence.Drain"),
    ("hp_line_at_hook", "PoisonSync.cs", "internal static void PointEnd(", "_sawLost.Clear(); _sawFrames = 0;\n                HitEvidence.PointEnd(_point);",
     "_sawLost.Clear(); _sawFrames = 0;\n                Drain();\n                HitEvidence.PointEnd(_point);", "PointEvidence.DrainOwn"),
    ("silence_logs_at_hook", "PoisonSync.cs", "internal static void ReportUnansweredSilences(", "_lateView[_lateCount] = kv.Value.ViewId;",
     'Plugin.Log.LogInfo("late"); _lateView[_lateCount] = kv.Value.ViewId;', "PoisonSync.ReportUnansweredSilences"),
    ("dispatch_saves", "SeatEvidence.cs", "internal static void Dispatch(", "_captures.Add(cap);", "Save(_queue); _captures.Add(cap);", "SeatEvidence.Dispatch"),
    ("dispatch_scans", "SeatEvidence.cs", "internal static void Dispatch(", "_captures.Add(cap);",
     "long fa0, fo0; Foreign(out fa0, out fo0); _captures.Add(cap);", "SeatEvidence.Foreign"),
    # F4: the aggregation (buckets, drift, cadence, percentiles) is the tick's
    ("dispatch_aggregates", "SeatEvidence.cs", "internal static void Dispatch(", "_captures.Add(cap);", "Aggregate(cap); _captures.Add(cap);", "SeatEvidence.Aggregate"),
    # F4: every hook-side loop is hard-capped
    ("admit_uncapped", "SeatEvidence.cs", "private static void Admit(", "i < a.Count && i < C.HitWindow.PENDING_CAP", "i < a.Count", "SeatEvidence.Admit"),
    ("card_slots_uncapped", "CardDrawEvidence.cs", "private static void C3(", "for (int i = 0; i < n && i < K.SL_CAP; i++) e.Slots[i]",
     "for (int i = 0; i < n; i++) e.Slots[i]", "CardDrawEvidence.C3"),
    ("card_close_at_dispatch", "CardDrawEvidence.cs", "internal static void Dispatch(", "e.Inc = _hookInc | (_hookLost > 0 ? K.INC_LOST : 0);",
     "e.Inc = _hookInc | (_hookLost > 0 ? K.INC_LOST : 0); if (_game != null) _game.Close(-1);", "CardDrawEvidenceCore.CardGame.Close"),
    ("dispatch_builds", "SeatEvidence.cs", "internal static void Dispatch(", "_nextCaptureTryMs = 0;\n            }", "_nextCaptureTryMs = 0;\n                BuildCaptures(false);\n            }",
     "SeatEvidence.BuildCaptures"),
    ("census_at_hook", "CardDrawEvidence.cs", "private static void C1(", "e.Pool = choice.cards;", "e.Pool = choice.cards; TakeCensus(e.Pool);",
     "CardDrawEvidence.TakeCensus"),
    ("card_fault_logs", "CardDrawEvidence.cs", "private static void Fault(", "_faultNote[i] = ex != null ? ex.GetType().Name : \"?\";",
     "_faultNote[i] = ex != null ? ex.GetType().Name : \"?\"; Plugin.Log.LogWarning(\"f\");", "CardDrawEvidence.Fault"),
    ("card_dispatch_builds", "CardDrawEvidence.cs", "internal static void Dispatch(", "_hookTaken = true;", "_hookTaken = true; BuildPending(false);", "CardDrawEvidence.BuildPending"),
    ("card_dispatch_drains", "CardDrawEvidence.cs", "internal static void Dispatch(", "_hookTaken = true;", "_hookTaken = true; DrainEvents();", "CardDrawEvidence.DrainBegin"),
]


def bound_filter(f, cls):
    # entries: the evidence files' hooks only (every other plugin file is walked, never an entry);
    # PoisonSync.cs also holds gameplay patches, so only its evidence hooks are entries
    if f not in BOUND_SOURCES:
        return False
    return not (f == "PoisonSync.cs" and not cls.endswith("EvidencePatch"))


def plugin_texts():
    """Every plugin source file: the bound walk is transitive over all of them (fix pass 3)."""
    return {f: read(os.path.join(PLUGIN, f)) for f in sorted(os.listdir(PLUGIN)) if f.endswith(".cs")}


# F5 (combat client lane): receiver shapes the walk must follow. ShapeTarget.Inner.Deep has an uncapped loop and is
# reached ONLY through the planted call; each shape must get it flagged, the base (no call) must be clean, a receiver
# the walk cannot read must be REFUSED, and the old one-level pattern (the walker mutant) must miss every shape.
SHAPE_BASE = """namespace CompetitiveRounds
{
    [HarmonyPatch(typeof(Foo), "Bar")]
    internal static class ShapeProbe_Patch
    {
        private static void Prefix()
        {
            int z = 0;
            /*CALL*/
        }
    }

    internal static class ShapeTarget
    {
        internal static Inner Held;

        internal sealed class Inner
        {
            internal Inner Next;
            internal void Deep(int n) { for (int i = 0; i < n; i++) { } }
        }
    }
}
"""
SHAPES = ["ShapeTarget.Held.Deep(z);", "ShapeTarget.Held.Next.Next.Deep(z);", "a.b.Deep(z);", "a.b.c.d.Deep(z);",
          "Make().Deep(z);", "arr[0].Deep(z);", "a?.b?.Deep(z);", "a.b.Deep<int>(z);", "a . b\n                .Deep (z);",
          "System.Linq.Enumerable.Empty<int>().Deep(z);"]
SHAPE_REFUSED = "new int[] { 1 }.Deep(z);"
SHAPE_FRAMEWORK = "Encoding.UTF8.Deep(z);"   # a framework root: no plugin target (control for the typed chain;
                                             # a root that is not itself a FORBIDDEN token, unlike Plugin.Log)


def old_member_uses(body):
    """The one-level pattern the walk used before F5 (the walker mutant)."""
    call = re.compile(r"(?<![\w.])(?:(?P<q>\w+)\.)?(?P<m>\w+)\s*\(")
    ref = re.compile(r"(?<![\w.])(?:(?P<q>\w+)\.)?(?P<m>\w+)\b(?!\s*[\(\w])")
    return ([("one" if c.group("q") else None, c.group("q"), c.group("m"), True) for c in call.finditer(body)]
            + [("one" if c.group("q") else None, c.group("q"), c.group("m"), False) for c in ref.finditer(body)])


def shape_section():
    sys.path.insert(0, HERE)
    import bound_check
    want = "ShapeTarget.Inner.Deep"

    def run(shape):
        f, _ = bound_check.check({"ShapeProbe.cs": SHAPE_BASE.replace("/*CALL*/", shape)})
        return f

    base = run("")
    control = not base
    hits = [s for s in SHAPES if any(x[1] == want for x in run(s))]
    refused = [x for x in run(SHAPE_REFUSED) if x[1] == "ShapeProbe_Patch.Prefix" and "cannot read" in x[2]]
    framework = run(SHAPE_FRAMEWORK)
    saved = bound_check.member_uses
    bound_check.member_uses = old_member_uses
    try:
        old_hits = [s for s in SHAPES if any(x[1] == want for x in run(s))]
    finally:
        bound_check.member_uses = saved
    ok = control and len(hits) == len(SHAPES) and bool(refused) and not framework and not old_hits
    print("receiver shapes (F5): base without the call clean=%s; shapes followed %d of %d%s; an unreadable receiver refused=%s;"
          " a framework root followed nowhere=%s; walker mutant (the old one-level pattern) follows %d of %d (must be 0)" % (
              control, len(hits), len(SHAPES), "" if len(hits) == len(SHAPES) else " MISSING " + repr(sorted(set(SHAPES) - set(hits))),
              bool(refused), not framework, len(old_hits), len(SHAPES)))
    return ok


def bound_section():
    """F4: no forbidden operation is reachable from an evidence hook or a
    game-over dispatch. Base clean and non-vacuous; a comment naming a token
    is not a finding (negative control); every mutant is flagged at its
    planted method and nowhere else."""
    sys.path.insert(0, HERE)
    import bound_check
    texts = plugin_texts()
    ok = True
    findings, closure = bound_check.check(texts, bound_filter)
    missing = [m for m in BOUND_REQUIRED if m not in closure]
    outside = sorted(c for c in closure if not any(c.startswith(s[:-3] + ".") or c.startswith(s[:-3] + "_") for s in BOUND_SOURCES))
    print("bound check: %d plugin files walked; %d methods reachable from the hooks and dispatches (%d outside the evidence files); "
          "findings %d; required reached %s"
          % (len(texts), len(closure), len(outside), len(findings), "all" if not missing else "MISSING " + ",".join(missing)))
    print("  reached outside the evidence files:", ", ".join(outside))
    # fix pass 4 (F4): the hook-owned collection sweep, and the framework-named properties the walk does not
    # follow through an undeclared receiver (Count, Length, Key, Value, Keys, Values, Current)
    print("  hook-owned collection sweep (file, field, reached operations, insert sites, insert sites guarded by a cap):")
    for row in bound_check.LAST_SWEEP:
        print("    plugin/%s %s: %d, %d, %d" % row)
    print("  member uses resolved by name (a result or untyped receiver, F5):", bound_check.LAST_CHAINED[0] if bound_check.LAST_CHAINED else 0)
    print("  plugin properties with a framework name, not followed through an undeclared receiver:",
          ", ".join(bound_check.LAST_FRAMEWORK_NAMED))
    if not bound_check.LAST_SWEEP or any(r[3] != r[4] for r in bound_check.LAST_SWEEP):
        ok = False
    for f in findings:
        print("  FORBIDDEN in hook-time code: plugin/%s %s uses %s" % f)
    ok = ok and not findings and not missing
    ctrl = dict(texts)
    ctrl["HitEvidence.cs"] = ctrl["HitEvidence.cs"].replace("else { _refusedPoint += _point.TakeRefused(); _point.Clear(); }",
                                                      'else { _refusedPoint += _point.TakeRefused(); _point.Clear(); /* Plugin.Log.LogInfo("x"); File.WriteAllText; _point.Add(1); */ }', 1)
    cf, _ = bound_check.check(ctrl, bound_filter)
    print("bound negative control (a token in a comment is not a finding):", "PASS" if not cf else "FAIL %s" % cf)
    ok = ok and not cf
    caught = 0
    every = [(name, [(f, member, old, new)], want) for name, f, member, old, new, want in BOUND_MUTANTS] + BOUND_MULTI
    for name, edits, want in every:
        mt = dict(texts)
        good = True
        for f, member, old, new in edits:
            try:
                mt[f] = class_checks.apply_edits(mt[f], [(member, old, new)])
            except class_checks.EditError as exc:
                print("BAD bound mutant %s (plugin/%s): %s" % (name, f, exc))
                good = False
                break
        if not good:
            ok = False
            continue
        mf, mclosure = bound_check.check(mt, bound_filter)
        target = any(x[1] == want for x in mf)
        # control: nothing the base already reached is flagged except the planted method
        control = all(x[1] == want or x[1] not in closure for x in mf)
        hit = target and control
        caught += hit
        ok = ok and hit
        print("%s bound mutant %s: %s flagged=%s; no other base-reached method flagged=%s" % ("CAUGHT" if hit else "MISSED", name, want, target, control))
    print("bound mutants: %d of %d caught" % (caught, len(every)))
    return ok


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def read(path):
    return open(path, "rb").read().decode("utf-8").replace("\r\n", "\n")


def classes(text):
    """Every [HarmonyPatch]-attributed class, from its first attribute line to
    its closing brace, verbatim."""
    out = []
    for m in re.finditer(r"(?m)^(    \[HarmonyPatch[^\n]*\n)    internal static class (\w+)\b", text):
        start, name = m.start(1), m.group(2)
        i = text.index("{", m.end())
        depth = 0
        for j in range(i, len(text)):
            if text[j] == "{":
                depth += 1
            elif text[j] == "}":
                depth -= 1
                if depth == 0:
                    out.append((name, text[start:j + 1]))
                    break
    return out


def hook_classes():
    """(file, class name, body) of every evidence hook class, in generation order."""
    found = []
    for f in SOURCES:
        for name, body in classes(read(os.path.join(PLUGIN, f))):
            # PoisonSync.cs also holds gameplay patches; only its evidence hooks belong here
            if f == "PoisonSync.cs" and not name.endswith("EvidencePatch"):
                continue
            found.append((f, name, body))
    return found


def generate():
    found = hook_classes()
    names = sorted(n for _, n, _ in found)
    return names, HEADER + "\n\n".join(body for _, _, body in found) + "\n}\n"


def hook_member(target):
    """The member of a hook mutant's edit: the target hook's class in Hooks.g.cs."""
    return "internal static class %s\n" % target


STUBS_LABEL = "tools/tests/seat-evidence-hooks/Stubs.cs"
# planted positives for the stand-in coverage check: one stand-in member removed, one stand-in type renamed away
COVERAGE_CONTROLS = [
    ("        internal static void BlockSent(PhotonView v, string m, RpcTarget t) { throw Planted.Fault(); }\n", "",
     "stand-in SeatEvidence lacks BlockSent", "SeatEvidence.BlockSent removed from a copy of Stubs.cs"),
    ("    internal static class PointEvidence\n", "    internal static class PointEvidenceX\n",
     "plugin type PointEvidence", "PointEvidence renamed away in a copy of Stubs.cs"),
]


def class_section():
    """The two static checks by class (class_checks.py), before any build.
    1. Every mutant edit, hook and bound, applies EXACTLY ONCE inside its
       named member (a miss or a double is a named BAD line).
    2. Stand-in coverage: every member of a Stubs.cs type that the copied hook
       classes reach as Type.Member is declared there, and every plugin type
       they name is stood in.
    Each check runs on a planted positive too, and must name it."""
    names, text = generate()
    texts = plugin_texts()
    rows = [(name, "work/Hooks.g.cs", text, [(hook_member(target), old, new)])
            for name, old, new, target, control in MUTANTS]
    for name, f, member, old, new, want in BOUND_MUTANTS:
        rows.append((name, "plugin/" + f, texts[f], [(member, old, new)]))
    for name, edits, want in BOUND_MULTI:
        for f in sorted(set(e[0] for e in edits), key=[e[0] for e in edits].index):
            rows.append((name, "plugin/" + f, texts[f], [(m, o, n) for ff, m, o, n in edits if ff == f]))
    ok, lines = class_checks.check_mutants(rows)
    name, old, new, target, control = MUTANTS[0]
    c1, l1 = class_checks.mutant_check_controls(name, "work/Hooks.g.cs", text, [(hook_member(target), old, new)])
    name, f, member, old, new, want = BOUND_MUTANTS[0]
    c2, l2 = class_checks.mutant_check_controls(name, "plugin/" + f, texts[f], [(member, old, new)])
    for line in lines + l1 + l2:
        print(line)
    declared = {STUBS_LABEL: read(os.path.join(HERE, "Stubs.cs")),
                "tools/tests/seat-evidence-hooks/Program.cs": read(os.path.join(HERE, "Program.cs")),
                "work/Hooks.g.cs": text}
    pieces = []
    for f, cname, body in hook_classes():
        start = texts[f].index(body)
        pieces.append(dict(label="plugin/" + f, text=texts[f], start=start, end=start + len(body)))
    plugin = dict(("plugin/" + f, t) for f, t in texts.items())
    gaps, line = class_checks.coverage(declared, pieces, plugin)
    for g in gaps:
        print(g)
    print(line)
    controls = True
    for old, new, expect, what in COVERAGE_CONTROLS:
        c, cl = class_checks.coverage_control(declared, pieces, plugin, None, STUBS_LABEL, old, new, expect, what)
        controls = controls and c
        print(cl[0])
    good = ok and c1 and c2 and not gaps and controls
    print("class checks (static, before any build):", "PASS" if good else "FAIL")
    return good


def build(tag, text):
    out = os.path.join(WORK, tag)
    os.makedirs(out, exist_ok=True)
    src = os.path.join(out, "Hooks.g.cs")
    open(src, "wb").write(text.encode("utf-8"))
    cmd = ["dotnet", "build", PROJ, "-c", "Release", "-nologo", "-v", "q",
           "-p:IntermediateOutputPath=" + os.path.join(out, "obj") + os.sep,
           "-p:OutDir=" + os.path.join(out, "bin") + os.sep, "-p:HooksSource=" + src]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout[-3000:], r.stderr[-2000:])
        return None
    return os.path.join(out, "bin", "HookTests.dll")


def run(dll, cases=()):
    r = subprocess.run(["dotnet", dll] + list(cases), capture_output=True, text=True)
    return r.returncode, r.stdout.strip()


def uncontained(text):
    """Calls into SeatEvidence (not SeatEvidenceCore) whose nearest enclosing
    block is not a try block. Comment lines are skipped."""
    bad = []
    for m in re.finditer(r"\bSeatEvidence\.\w+\(", text):
        line_start = text.rfind("\n", 0, m.start()) + 1
        if text[line_start:m.start()].lstrip().startswith("//"):
            continue
        depth, k = 0, m.start() - 1
        while k >= 0:
            c = text[k]
            if c == "}":
                depth += 1
            elif c == "{":
                if depth == 0:
                    break
                depth -= 1
            k -= 1
        if k < 0 or not text[:k].rstrip().endswith("try"):
            bad.append(text.count("\n", 0, m.start()) + 1)
    return bad


def main():
    os.makedirs(WORK, exist_ok=True)
    head = subprocess.run(["git", "-C", REPO, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    print("commit", head)
    before = {f: sha(os.path.join(PLUGIN, f)) for f in sorted(set(SOURCES + BOUND_SOURCES))}
    if not class_section():
        print("RESULT FAIL")
        return 1
    ok = True

    ok = shape_section() and ok
    ok = bound_section() and ok

    names, text = generate()
    print("hook classes found:", len(names))
    if names != EXPECTED:
        print("BAD hook set: missing", sorted(set(EXPECTED) - set(names)), "unexpected", sorted(set(names) - set(EXPECTED)))
        ok = False

    # call sites in the other plugin files, plus a negative control
    sites_ok = True
    for f in sorted(os.listdir(PLUGIN)):
        if not f.endswith(".cs") or f in ("SeatEvidence.cs", "SeatEvidenceCore.cs"):
            continue
        bad = uncontained(read(os.path.join(PLUGIN, f)))
        if bad:
            print("UNCONTAINED SeatEvidence call in plugin/%s at lines %s" % (f, bad))
            sites_ok = False
    ctrl_bad = uncontained("void F() { SeatEvidence.Tick(); }")
    ctrl_good = uncontained("void F() { try { SeatEvidence.Tick(); } catch { } }")
    control_ok = len(ctrl_bad) == 1 and not ctrl_good
    print("call sites contained:", sites_ok, "; negative control flagged:", control_ok)
    ok = ok and sites_ok and control_ok

    dll = build("base", text)
    if dll is None:
        print("BUILD FAILED (base)")
        return 1
    rc, out = run(dll)
    print(out)
    ok = ok and rc == 0

    caught = 0
    for name, old, new, target, control in MUTANTS:
        try:
            mtext = class_checks.apply_edits(text, [(hook_member(target), old, new)])
        except class_checks.EditError as exc:
            print("BAD mutant %s: %s" % (name, exc))
            ok = False
            continue
        mdll = build("mut_" + name, mtext)
        if mdll is None:
            print("BAD mutant %s: does not build" % name)
            ok = False
            continue
        trc, _ = run(mdll, [target])
        crc, _ = run(mdll, [control])
        hit = trc != 0 and crc == 0
        caught += hit
        ok = ok and hit
        print("%s mutant %s: target %s=%s; control %s=%s" % (
            "CAUGHT" if hit else "MISSED", name, target, "FAIL" if trc else "PASS", control, "PASS" if crc == 0 else "FAIL"))
    print("mutants: %d of %d caught" % (caught, len(MUTANTS)))
    unchanged = all(sha(os.path.join(PLUGIN, f)) == before[f] for f in before)
    print("tracked plugin files unchanged:", unchanged)
    ok = ok and unchanged
    print("RESULT", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
