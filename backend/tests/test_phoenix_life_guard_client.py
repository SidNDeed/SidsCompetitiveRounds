"""Client source checks for bug 429 (lane fix429-1211, review r2): under a
whole-room capability gate the owner alone issues a Phoenix death (a
non-owner's send is dropped at PUN's one send funnel), receivers refuse
nothing, and each charge completes one revive per life; plus the ungated
bug-401 diagnostic.

Each check is a function from source text to a list of problems, and
test_mutants_fail applies behaviour mutations (several per check) and
requires the named check to report a problem for every one.
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "plugin"
GUARD = PLUGIN / "PhoenixLifeGuard.cs"
FIXES = PLUGIN / "VanillaFixes.cs"
MAIN = PLUGIN / "Plugin.cs"
PEER = PLUGIN / "PeerBuildCore.cs"


def _read(p):
    return p.read_text(encoding="utf-8-sig").replace("\r\n", "\n")


def _code(src):
    """Source with comments removed and string literal contents emptied."""
    out = []
    i, n = 0, len(src)
    while i < n:
        c = src[i]
        if src.startswith("//", i):
            j = src.find("\n", i)
            i = n if j < 0 else j
        elif src.startswith("/*", i):
            j = src.find("*/", i + 2)
            i = n if j < 0 else j + 2
        elif c == '"':
            j = i + 1
            while j < n and src[j] != '"':
                j += 2 if src[j] == "\\" else 1
            out.append('""')
            i = j + 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _body(code, header_rx):
    m = re.search(header_rx, code)
    if not m:
        return None
    i = code.find("{", m.end())
    if i < 0:
        return None
    depth = 0
    for j in range(i, len(code)):
        if code[j] == "{":
            depth += 1
        elif code[j] == "}":
            depth -= 1
            if depth == 0:
                return code[i:j + 1]
    return None


CONSUMERS = (
    PLUGIN / "CombatEvidence.cs",
    PLUGIN / "NetworkSeatTelemetry.cs",
    PLUGIN / "TeamHoldPatches.cs",
    PLUGIN / "PoisonSync.cs",
)

_PHX_PATCH = '[HarmonyPatch(typeof(HealthHandler), "RPCA_Die_Phoenix")]'


def _class_after(src, attr_at):
    """The body of the first class declared after an attribute position."""
    m = re.compile(r"\bclass\s+\w+").search(src, attr_at)
    if not m:
        return None
    return _body(src, re.escape(src[m.start():m.end()]) + r"\b")


def check_send(src):
    code = _code(src)
    probs = []
    if 'internal const string PhoenixRpc = "RPCA_Die_Phoenix";' not in src:
        probs.append("the dropped method is not RPCA_Die_Phoenix")
    body = _body(code, r"static bool AllowSend\s*\(")
    if body is None:
        return probs + ["no AllowSend"]
    want = [
        ("if (methodName != PhoenixRpc) return true;", "a send of another method is dropped"),
        ("if (view == null || view.IsMine) return true;", "the owner's own send is dropped"),
        ("if (!Active()) return true;", "sends are dropped outside the gate"),
    ]
    at = -1
    for needle, why in want:
        k = body.find(needle)
        if k < 0 or k < at:
            probs.append(why)
        at = max(at, k)
    if not body.rstrip("} \n").endswith("return false;"):
        probs.append("a non-owner Phoenix send under the gate is not dropped")
    pat = _body(code, r"class\s+PhoenixOwnerSendPatch\b")
    if pat is None:
        return probs + ["no PhoenixOwnerSendPatch"]
    if "try { return PhoenixLifeGuard.AllowSend(__0, __1); }" not in pat:
        probs.append("the funnel prefix does not return AllowSend")
    for t in ("typeof(PhotonView)", "typeof(string)", "typeof(RpcTarget)",
              "typeof(Photon.Realtime.Player)", "typeof(bool)", "typeof(object[])"):
        if t not in pat:
            probs.append("the patched funnel is not RPC(view, method, target, player, encrypt, params): " + t)
    if 'AccessTools.Method(typeof(PhotonNetwork), "RPC"' not in src:
        probs.append("the send patch is not on PhotonNetwork.RPC")
    return probs


def check_no_refusal(guard_src, *consumer_srcs):
    """No prefix on RPCA_Die_Phoenix returns a value, in this lane's file or
    in the call's other consumers: the comment's claim that the serial
    prefix admits exactly what the body admits rests on it."""
    probs = []
    for name, src in [("guard", guard_src)] + [("consumer%d" % i, s) for i, s in enumerate(consumer_srcs)]:
        at = 0
        while True:
            k = src.find(_PHX_PATCH, at)
            if k < 0:
                break
            at = k + 1
            body = _class_after(src, k)
            if body is None:
                probs.append("%s: unreadable patch class" % name)
                continue
            if re.search(r"static\s+bool\s+\w+\s*\(", _code(body)):
                probs.append("%s: a patch on RPCA_Die_Phoenix returns a value" % name)
    return probs


def check_serial(src):
    code = _code(src)
    probs = []
    body = _body(code, r"static void NoteAdmitted\s*\(")
    if body is None:
        return ["no NoteAdmitted"]
    if "if (!data.isPlaying || data.dead) return;" not in body:
        probs.append("the serial does not follow vanilla's admission test")
    if "isRespawning" in body:
        probs.append("the serial reads isRespawning (vanilla admits a death while respawning)")
    if "_serial[pid] = n + 1;" not in body:
        probs.append("the serial is not advanced")
    pat = _body(code, r"class\s+PhoenixLifeSerialPatch\b")
    if pat is None:
        return probs + ["no PhoenixLifeSerialPatch"]
    if "[HarmonyPrefix]" not in pat or "PhoenixLifeGuard.NoteAdmitted(__instance)" not in pat:
        probs.append("the serial is not counted in a prefix (RespawnPlayer runs inside the body)")
    if "[HarmonyPostfix]" in pat:
        probs.append("the serial patch has a postfix")
    return probs


def check_complete(src):
    body = _body(_code(src), r"static bool MayComplete\s*\(")
    if body is None:
        return ["no MayComplete"]
    probs = []
    if "if (!Active()) return true;" not in body:
        probs.append("completion is changed outside the gate")
    if "if (serial != CurrentSerial(pid)) why =" not in body:
        probs.append("a charge for an older death still revives")
    if "else if (hh != null && !hh.isRespawning) why =" not in body:
        probs.append("a body already revived is revived again")
    if "if (why == null) return true;" not in body:
        probs.append("completion does not depend on the tests")
    # Data flow (r2 LOW): the only writes to why are its null start and the
    # two refusal reasons, all before the success test, so nothing between a
    # refusal and the test can clear it.
    writes = [mm.start() for mm in re.finditer(r"\bwhy\s*=(?!=)", body)]
    succ = body.find("if (why == null) return true;")
    if len(writes) != 3 or "string why = null;" not in body or succ < 0 or max(writes) > succ:
        probs.append("a refusal reason can be cleared before the success test")
    k = body.find("if (why == null) return true;")
    if k < 0 or "return false;" not in body[k:]:
        probs.append("a refused completion is not refused")
    return probs


def check_quorum(src):
    body = _body(_code(src), r"static bool AllFightersCapable\s*\(")
    if body is None:
        return ["no AllFightersCapable"]
    probs = []
    if "if (fighterCount == 0) return false;" not in body:
        probs.append("an empty fighter list does not fail closed")
    if "if (actor == null) return false;" not in body:
        probs.append("an unreadable entry does not fail the census closed")
    if "IsSpectatorReplicated(" not in body:
        probs.append("the quorum does not use the replicated spectator role")
    k = body.find("if (!(v is int) || (int)v != CapabilityValue)")
    if k < 0 or "all = false;" not in body[k:k + 120]:
        probs.append("an incapable fighter does not fail the quorum")
    return probs


# The other fixes' room-edge resets, in the order they stand at the head of
# OnJoinedRoom (bug 475's pick fence before, bug 472's verdict after).
_JOIN_PEER_RESETS = (
    "try { PickCallInFence.ResetForRoomChange(); } catch { }",
    "try { PoisonSync.ResetVerdict(); } catch { }",
)


def check_reset(main_src, guard_src):
    m, g = _code(main_src), _code(guard_src)
    probs = []
    call = "PhoenixLifeGuard.ResetForRoomChange();"
    left = _body(m, r"public void OnLeftRoom\s*\(\s*\)")
    if left is None or left.count(call) != 1:
        probs.append("OnLeftRoom does not reset once")
    disc = _body(m, r"public void OnDisconnected\s*\(")
    if disc is None or disc.count(call) != 1:
        probs.append("OnDisconnected does not reset once")
    else:
        r = disc.find("return;")
        if r >= 0 and disc.find(call) > r:
            probs.append("OnDisconnected resets after an early return")
    join = _body(m, r"public void OnJoinedRoom\s*\(\s*\)")
    # First = before anything else the join does. Only the other fixes'
    # room-edge clears of their own state (named, a closed list) may share
    # the head of OnJoinedRoom with it; their order there changes nothing.
    head = join[1:].lstrip() if join is not None else ""
    for peer in _JOIN_PEER_RESETS:
        if head.startswith(peer):
            head = head[len(peer):].lstrip()
    if join is None or not head.startswith("try { " + call):
        probs.append("OnJoinedRoom does not reset first")
    body = _body(g, r"static void ResetForRoomChange\s*\(")
    if body is None:
        return probs + ["no ResetForRoomChange"]
    for needle, why in (("_serial.Clear();", "serials survive a room edge"),
                        ("_oobSinceRevive.Clear();", "401 watches survive a room edge"),
                        ("ResetDiag(DiagKey);", "the verdict budget survives a room edge"),
                        ("ResetDiag(Diag401Key);", "the 401 budget survives a room edge")):
        if needle not in body:
            probs.append(why)
    return probs


def check_no_latch(src):
    probs = []
    if "typeof(GM_ArmsRace)" in src:
        probs.append("a game-start or point-boundary latch patch remains")
    if re.search(r"\b_latch", _code(src)):
        probs.append("a latched verdict remains")
    act = _body(_code(src), r"static bool Active\s*\(")
    if act is None or "AllFightersCapable(out fighters, out missing)" not in act:
        probs.append("Active does not judge the room live")
    # r2 LOW: the per-frame cache may answer only within the frame it was
    # filled; any other condition on it holds an old verdict (a latch).
    elif "if (Time.frameCount == _cacheFrame) return _cacheVerdict;" not in act \
            or act.count("return _cacheVerdict;") != 1:
        probs.append("Active answers from a verdict held beyond its frame")
    return probs


def check_diag_budget(src):
    code = _code(src)
    probs = []
    for name in ("NoteRevived", "NoteDeath"):
        body = _body(code, r"static void %s\s*\(" % name) or ""
        r = body.find("TryReserveDiag(Diag401Key")
        w = body.find("WriteReservedDiag(")
        if r < 0 or w < 0 or r > w:
            probs.append("%s builds its line before reserving the budget" % name)
    if "DiagLimited(" in code:
        probs.append("a diagnostic line is built before its budget is reserved")
    return probs


def check_stage(guard_src, main_src):
    """cr_phx2 is staged only while both patches attached and the mod is
    enabled, and revoked in the compatibility gate beside cr_pois2."""
    g, m = _code(guard_src), _code(main_src)
    probs = []
    if "internal static bool PatchesLive { get { return SendLive && SerialLive; } }" not in g:
        probs.append("the capability does not need both patches attached")
    body = _body(g, r"static void StageCapability\s*\(")
    if body is None:
        return probs + ["no StageCapability"]
    pl = body.find("if (!PatchesLive)")
    md = body.find("if (Plugin.modDisabled) { _stageFailedPermanently = true; return; }")
    st = body.find("local.SetCustomProperties(")
    if pl < 0 or st < 0 or pl > st:
        probs.append("a machine whose patches did not attach can stage the capability")
    elif "_stageFailedPermanently = true;" not in body[pl:pl + 120] or "return;" not in body[pl:st]:
        probs.append("an unattached patch does not stop the stage")
    if md < 0 or md > st:
        probs.append("a disabled mod can stage the capability")
    p = m.find("PoisonSync.RevokeCapability();")
    r = m.find("PhoenixLifeGuard.RevokeCapability();")
    if p < 0 or r < 0 or abs(r - p) > 4000:
        probs.append("cr_phx2 is not revoked beside cr_pois2 in the compatibility gate")
    return probs


def check_wiring(main_src, fixes_src, peer_src):
    m, f = _code(main_src), _code(fixes_src)
    probs = []
    for needle in ("PhoenixLifeGuard.StageCapability(", "PhoenixLifeGuard.RevokeCapability()"):
        if m.count(needle) != 1:
            probs.append("Plugin.cs: %s occurs %d times (want 1)" % (needle, m.count(needle)))
    if m.count("PhoenixLifeGuard.ResetForRoomChange()") != 3:
        probs.append("Plugin.cs: the reset is not on exactly the three room edges")
    if f.count("PhoenixLifeGuard.StageCapability(") != 1:
        probs.append("VanillaFixes.cs: no pre-join stage")
    if '"cr_phx2"' not in peer_src:
        probs.append("PeerBuildCore.ValueKeys lacks cr_phx2")
    if '"cr_phx1"' in peer_src:
        probs.append("PeerBuildCore.ValueKeys still lists cr_phx1")
    return probs


def check_saferespawn(fixes_src):
    code = _code(fixes_src)
    probs = []
    pre = _body(code, r"static bool BeforeRespawn\s*\(")
    if pre is None or "PhoenixLifeGuard.CurrentSerial(playerIDToRevive)" not in pre \
            or "SafeRespawn(__instance, playerIDToRevive, serial)" not in pre:
        probs.append("the charge does not carry the serial of its death")
    body = _body(code, r"IEnumerator SafeRespawn\s*\(")
    if body is None:
        return probs + ["no SafeRespawn"]
    gate = body.find("if (!PhoenixLifeGuard.MayComplete(playerIDToRevive, lifeSerial, target.data.healthHandler))")
    rev = body.find("target.data.healthHandler.Revive(isFullRevive: false);")
    blk = body.find("RPCA_DoBlock(firstBlock: true)")
    if gate < 0 or rev < 0 or blk < 0 or not (gate < rev < blk):
        probs.append("Revive and block are not behind the one-life test")
    elif "yield break;" not in body[gate:rev]:
        probs.append("a refused completion still revives")
    if body.count("Revive(isFullRevive: false)") != 1:
        probs.append("SafeRespawn revives on more than one path")
    return probs


def check_diag401(fixes_src, guard_src):
    f, g = _code(fixes_src), _code(guard_src)
    probs = []
    body = _body(f, r"IEnumerator SafeRespawn\s*\(") or ""
    rev = body.find("target.data.healthHandler.Revive(isFullRevive: false);")
    nr = body.find("PhoenixLifeGuard.NoteRevived(target);")
    if rev < 0 or nr < rev:
        probs.append("no position line after a completed revive")
    fin = _body(g, r"class\s+PhoenixDiagFinalDeathPatch\b")
    if fin is None or "NoteDeath(" not in fin:
        probs.append("a final death does not close the watch")
    oob = _body(g, r"class\s+PhoenixDiagBoundaryPatch\b")
    if oob is None or "NoteBoundaryHit(" not in oob:
        probs.append("boundary hits are not counted")
    return probs



CHECKS = {
    "send": ((GUARD,), check_send),
    "no_refusal": ((GUARD,) + CONSUMERS, check_no_refusal),
    "serial": ((GUARD,), check_serial),
    "complete": ((GUARD,), check_complete),
    "saferespawn": ((FIXES,), check_saferespawn),
    "quorum": ((GUARD,), check_quorum),
    "reset": ((MAIN, GUARD), check_reset),
    "no_latch": ((GUARD,), check_no_latch),
    "diag_budget": ((GUARD,), check_diag_budget),
    "stage": ((GUARD, MAIN), check_stage),
    "wiring": ((MAIN, FIXES, PEER), check_wiring),
    "diag401": ((FIXES, GUARD), check_diag401),
}

_RESET_LINE = "            try { PhoenixLifeGuard.ResetForRoomChange(); } catch { }"

# Behaviour mutants: (check, file, old, new), the old text occurring once.
MUTANTS = [
    ("send", GUARD, "            if (methodName != PhoenixRpc) return true;\n", ""),
    ("send", GUARD, "if (view == null || view.IsMine) return true;", "if (view == null) return true;"),
    ("send", GUARD, "            if (!Active()) return true;\n            if (VanillaFixSupport.TryReserveDiag(DiagKey, 8))\n                VanillaFixSupport.WriteReservedDiag(Tag + \" Phoenix death for view \"",
     "            if (VanillaFixSupport.TryReserveDiag(DiagKey, 8))\n                VanillaFixSupport.WriteReservedDiag(Tag + \" Phoenix death for view \""),
    ("send", GUARD, "try { return PhoenixLifeGuard.AllowSend(__0, __1); }",
     "try { PhoenixLifeGuard.AllowSend(__0, __1); return true; }"),
    ("no_refusal", GUARD, "        private static void Prefix(HealthHandler __instance)\n        {\n            try { PhoenixLifeGuard.NoteAdmitted(__instance); } catch { }\n        }",
     "        private static bool Prefix(HealthHandler __instance)\n        {\n            try { PhoenixLifeGuard.NoteAdmitted(__instance); } catch { }\n            return false;\n        }"),
    ("serial", GUARD, "if (!data.isPlaying || data.dead) return;", "if (!data.isPlaying || data.dead || hh.isRespawning) return;"),
    ("serial", GUARD, "        [HarmonyPrefix]\n        private static void Prefix(HealthHandler __instance)\n        {\n            try { PhoenixLifeGuard.NoteAdmitted",
     "        [HarmonyPostfix]\n        private static void Postfix(HealthHandler __instance)\n        {\n            try { PhoenixLifeGuard.NoteAdmitted"),
    ("complete", GUARD, "                if (why == null) return true;\n                if (VanillaFixSupport.TryReserveDiag(DiagKey, 8))\n                    VanillaFixSupport.WriteReservedDiag(Tag + \" Phoenix revive",
     "                return true;\n                if (VanillaFixSupport.TryReserveDiag(DiagKey, 8))\n                    VanillaFixSupport.WriteReservedDiag(Tag + \" Phoenix revive"),
    ("complete", GUARD, 'if (serial != CurrentSerial(pid)) why = "a later death was admitted";\n                else ', ""),
    ("complete", GUARD, '                else if (hh != null && !hh.isRespawning) why = "the body was already revived";\n', ""),
    ("saferespawn", FIXES, "            if (!PhoenixLifeGuard.MayComplete(playerIDToRevive, lifeSerial, target.data.healthHandler))\n                yield break;\n", ""),
    ("quorum", GUARD, "if (fighterCount == 0) return false;", "if (fighterCount == 0) return true;"),
    ("quorum", GUARD, "if (!(v is int) || (int)v != CapabilityValue)", "if (false)"),
    ("quorum", GUARD, "if (actor == null) return false;", "if (actor == null) continue;"),
    # OnDisconnected (bug 472's comment ends at "edge" there, and goes on in OnJoinedRoom)
    ("reset", MAIN, "PickCallInFence.ResetForRoomChange(); } catch { }\n" + _RESET_LINE + "   // bug 429 r2: every room edge\n"
     "            try { PoisonSync.ResetVerdict(); } catch { }   // bug 472: every room edge\n",
     "PickCallInFence.ResetForRoomChange(); } catch { }\n"
     "            try { PoisonSync.ResetVerdict(); } catch { }   // bug 472: every room edge\n"),
    # OnJoinedRoom: the reset taken out
    ("reset", MAIN, "PickCallInFence.ResetForRoomChange(); } catch { }\n" + _RESET_LINE + "   // bug 429 r2: every room edge\n"
     "            try { PoisonSync.ResetVerdict(); } catch { }   // bug 472: every room edge;",
     "PickCallInFence.ResetForRoomChange(); } catch { }\n"
     "            try { PoisonSync.ResetVerdict(); } catch { }   // bug 472: every room edge;"),
    # OnJoinedRoom: other work put before the reset (the peer list is closed)
    ("reset", MAIN, "anything this join starts can reach a call-in.\n            try { PickCallInFence.ResetForRoomChange(); } catch { }\n" + _RESET_LINE,
     "anything this join starts can reach a call-in.\n            try { PickCallInFence.ResetForRoomChange(); } catch { }\n"
     "            AvatarDefaults.Evaluate(\"join\");\n" + _RESET_LINE),
    ("reset", MAIN, "ResetDiag(PhoenixLifeGuard.Diag401Key); } catch { }\n" + _RESET_LINE + "\n",
     "ResetDiag(PhoenixLifeGuard.Diag401Key); } catch { }\n"),
    ("reset", GUARD, "            _serial.Clear();\n", ""),
    ("no_latch", GUARD, "if (Time.frameCount == _cacheFrame) return _cacheVerdict;",
     "if (_cacheFrame >= 0) return _cacheVerdict;"),
    ("complete", GUARD, "                if (why == null) return true;\n                if (VanillaFixSupport.TryReserveDiag(DiagKey, 8))\n                    VanillaFixSupport.WriteReservedDiag(Tag + \" Phoenix revive",
     "                why = null;\n                if (why == null) return true;\n                if (VanillaFixSupport.TryReserveDiag(DiagKey, 8))\n                    VanillaFixSupport.WriteReservedDiag(Tag + \" Phoenix revive"),
    ("diag_budget", GUARD, "                _oobSinceRevive[pid] = 0;\n                if (!VanillaFixSupport.TryReserveDiag(Diag401Key, 12)) return;\n",
     "                _oobSinceRevive[pid] = 0;\n"),
    ("stage", GUARD, "return SendLive && SerialLive;", "return SerialLive;"),
    ("stage", GUARD, "                if (!PatchesLive)\n                {\n                    _stageFailedPermanently = true;", "                if (false)\n                {\n                    _stageFailedPermanently = true;"),
    ("stage", GUARD, "                if (Plugin.modDisabled) { _stageFailedPermanently = true; return; }\n", ""),
    ("wiring", PEER, '"cr_phx2", ', '"cr_phx1", '),
    ("diag401", FIXES, "                PhoenixLifeGuard.NoteRevived(target);   // bug 401 diagnostic, no behaviour\n", ""),
]


def _run(key, override=None):
    paths, fn = CHECKS[key]
    srcs = []
    for p in paths:
        srcs.append(override[1] if override and override[0] == p else _read(p))
    return fn(*srcs)


def test_checks_pass_on_the_tree():
    for key in CHECKS:
        probs = _run(key)
        assert probs == [], "%s: %s" % (key, probs)


def test_mutants_fail():
    assert {k for k, _, _, _ in MUTANTS} == set(CHECKS)
    for key, path, old, new in MUTANTS:
        assert path in CHECKS[key][0], "mutant %s edits a file its check does not read" % key
        src = _read(path)
        assert src.count(old) == 1, "mutant %s: its anchor occurs %d times: %r" % (key, src.count(old), old[:50])
        assert _run(key, (path, src.replace(old, new))) != [], "mutant %s survived its check: %r" % (key, old[:50])
