"""Client source checks for bug 472 (lane fix472-1211, after review r2).

The damage-over-time protocol replaced vanilla for a modded victim even when
another fighter in the room did not run the mod. The fix gates CapableVictim,
v3 activation, its offer and its acknowledgement, and the ghost fallback on
ONE room verdict that rides the point boundary: whoever sends RPCA_NextRound
and carries cr_pois4 judges every fighter and sends the verdict as a reliable
event just before the call (a prefix on PUN's send funnel); every machine
applies, at its own execution of that boundary, the verdict received from
the boundary's own sender, or 0 without one. A game start sets 0. The
boundary's sender writes the applied value to cr_pois_f for entrants.

Each check is a function from source text to a list of problems, and
test_mutants_fail applies behaviour mutations (several for some checks)
and requires the named check to report a problem for every one.
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "plugin"
SYNC = PLUGIN / "PoisonSync.cs"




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


def _between(code, start_rx, end_rx):
    m = re.search(start_rx, code)
    if not m:
        return None
    e = re.compile(end_rx).search(code, m.end())
    return code[m.start():e.start() if e else len(code)]


def check_gate(s, f, m, p):
    body = _body(_code(s), r"static bool CapableVictim\s*\(")
    if body is None:
        return ["no CapableVictim"]
    probs = []
    if body.count("RoomVerdictOn()") != 1:
        probs.append("CapableVictim does not read the published verdict once")
    g = body.find("if (!RoomVerdictOn()) return false;")
    o = body.find("owner.CustomProperties")
    if g < 0 or o < 0 or g > o:
        probs.append("the verdict is not read before the owner's capability")
    return probs


def check_verdict_on(s, f, m, p):
    body = _body(_code(s), r"static bool RoomVerdictOn\s*\(")
    if body is None:
        return ["no RoomVerdictOn"]
    probs = []
    if "if (!PatchesLive || Plugin.modDisabled) return false;" not in body:
        probs.append("the verdict is on with the patches down or the mod disabled")
    if "return _inForce == 1;" not in body:
        probs.append("the verdict does not answer from the verdict in force")
    if "catch { return false; }" not in body:
        probs.append("a fault does not read as vanilla")
    return probs


def check_census(s, f, m, p):
    code = _code(s)
    probs = []
    body = _body(code, r"static List<Photon\.Realtime\.Player> RawNonSpectators\s*\(")
    if body is None:
        return ["no RawNonSpectators"]
    if "if (list[i] == null) return null;" not in body:
        probs.append("a null entry gives a partial list")
    if "catch { return null; }" not in body:
        probs.append("a fault gives a partial list")
    if "if (list == null) return null;" not in body:
        probs.append("a missing list is not unreadable")
    j = _body(code, r"static bool JudgeAllCapable\s*\(")
    if j is None or 'if (list == null) { detail = ""; return false; }' not in j \
            or 'if (list.Count == 0) { detail = ""; return false; }' not in j:
        probs.append("an unreadable or empty census does not fail closed")
    h = _body(code, r"static bool HasCap\s*\(")
    if h is None or "TryGetValue(CapabilityProp, out v) && v is int && (int)v == CapabilityValue" not in h:
        probs.append("a missing or mistyped capability counts as capable")
    if j is None or "if (!ok) all = false;" not in j or "bool ok = HasCap(p);" not in j:
        probs.append("an incapable fighter can count as capable in the census")
    return probs


def check_cap_key(s, f, m, p):
    probs = []
    if 'internal const string CapabilityProp = "cr_pois4";' not in s:
        probs.append("the whole-room capability key is not cr_pois4 (older builds read cr_pois2)")
    if '"cr_pois4"' not in p or '"cr_pois2"' in p:
        probs.append("PeerBuildCore does not list cr_pois4 in place of cr_pois2")
    return probs


def _send_class(s):
    return _body(s, r"class\s+PoisonVerdictSendPatch\b")


def check_send(s, f, m, p):
    cls = _send_class(s)
    if cls is None:
        return ["no PoisonVerdictSendPatch"]
    probs = []
    if 'AccessTools.Method(typeof(PhotonNetwork), "RPC", new[] {' not in cls \
            or "typeof(PhotonView), typeof(string), typeof(RpcTarget), typeof(Photon.Realtime.Player)," not in cls \
            or "typeof(bool), typeof(object[]) });" not in cls:
        probs.append("the verdict is not sent from PUN's one RPC send funnel")
    if 'if (__1 == "RPCA_NextRound" || PoisonSync.IsFirstPointCallIn(__1)) PoisonSync.SendVerdictBeforeBoundary();' not in cls:
        probs.append("the verdict is not sent for the point boundary and the first point's call-in alone")
    if "if (exception == null) PoisonSync.VerdictSendLive = true;" not in cls:
        probs.append("VerdictSendLive is not set only on attach")
    if "return false" in cls:
        probs.append("the send patch can refuse the call")
    return probs


def check_order(s, f, m, p):
    cls = _send_class(s)
    if cls is None:
        return ["no PoisonVerdictSendPatch"]
    probs = []
    i = cls.find("[HarmonyPrefix]")
    j = cls.find("private static void Prefix(string __1)")
    if i < 0 or j < i or "[HarmonyPostfix]" in cls or "[HarmonyFinalizer]" in cls:
        probs.append("the verdict is not sent BEFORE the boundary call (a prefix on the funnel)")
    body = _body(_code(s), r"static void SendVerdictBeforeBoundary\s*\(")
    if body is None:
        return probs + ["no SendVerdictBeforeBoundary"]
    r = body.find("PhotonNetwork.RaiseEvent(")
    h = body.find("_nextValue = sent ? v : 0;")
    if r < 0 or h < r:
        probs.append("the sender holds its value before the send's outcome is known")
    return probs


def check_judge(s, f, m, p):
    code = _code(s)
    body = _body(code, r"static void SendVerdictBeforeBoundary\s*\(")
    if body is None:
        return ["no SendVerdictBeforeBoundary"]
    probs = []
    if "if (local == null || !LocalCapable()) return;" not in body:
        probs.append("an incapable machine sends a verdict")
    if "int v = JudgeAllCapable(out detail) ? 1 : 0;" not in body:
        probs.append("the verdict is not the room's census")
    if "VerdictEventCode, new object[] { v }," not in body or "ReceiverGroup.Others" not in body \
            or "SendOptions.SendReliable" not in body:
        probs.append("the verdict is not one reliable event to the others")
    if "_nextValue = sent ? v : 0;" not in body or "_nextFrom = local.ActorNumber;" not in body:
        probs.append("the sender does not hold what the others receive (a failed send must hold 0)")
    lc = _body(code, r"static bool LocalCapable\s*\(")
    if lc is None or "return PatchesLive && !Plugin.modDisabled && HasCap(PhotonNetwork.LocalPlayer);" not in lc:
        probs.append("LocalCapable does not read this machine's own advertised capability")
    return probs


def check_apply(s, f, m, p):
    body = _body(_code(s), r"static void ApplyAtBoundary\s*\(")
    if body is None:
        return ["no ApplyAtBoundary"]
    probs = []
    if "bool had = _nextValue >= 0 && boundarySender >= 0 && _nextFrom == boundarySender;" not in body:
        probs.append("a verdict is applied that the boundary's own sender did not send")
    if "int v = had ? _nextValue : 0;" not in body:
        probs.append("a boundary without its sender's verdict does not apply 0")
    i = body.find("_nextValue = -1;")
    j = body.find("_nextFrom = -1;")
    k = body.find("SetInForce(v,")
    if i < 0 or j < 0 or k < 0 or i > k or j > k:
        probs.append("a verdict can be applied again at a later boundary")
    if "PublishInForce(boundarySender, had);" not in body or body.find("PublishInForce(") < k:
        probs.append("the boundary does not publish the applied value for entrants")
    return probs


def check_boundary(s, f, m, p):
    code = _code(s)
    probs = []
    nb = _body(code, r"static void NotePointBoundary\s*\(")
    if nb is None or nb.count("ApplyAtBoundary(boundarySender);") != 1 \
            or "PoisonRpcStampPatch.TrySenderFor(gm.view.ViewID, out boundarySender);" not in nb:
        probs.append("the point boundary does not apply its own sender's verdict once")
    elif nb.find("ApplyAtBoundary(") > nb.find("_ledger.Fence("):
        probs.append("the verdict is applied after the ledger fence")
    ts = _body(code, r"static bool TrySenderFor\s*\(")
    if ts is None or "sender = _cur.Has && _cur.View == viewId ? _cur.Sender : -1;" not in ts:
        probs.append("the boundary's sender is read from a call that is not the boundary")
    if "f.Sender = __1 != null ? __1.ActorNumber : -1;" not in code:
        probs.append("the executing call's sender is not recorded")
    pt = _body(code, r"class\s+PoisonPointBoundaryPatch\b")
    if pt is None or "private static void After(GM_ArmsRace __instance)" not in pt:
        probs.append("the boundary postfix signature changed")
    return probs


def _other_event_codes():
    codes = {}
    for f in sorted(PLUGIN.glob("*.cs")):
        if f.name == "PoisonSync.cs":
            continue
        for mm in re.finditer(r"const byte (EVT_\w+|EventCode) = (\d+);", _read(f)):
            codes.setdefault(int(mm.group(2)), []).append(f.name + ":" + mm.group(1))
    return codes


def check_event(s, f, m, p):
    code = _code(s)
    probs = []
    od = _body(code, r"static void OnVerdictEventData\s*\(")
    if od is None or "if (e.Code != VerdictEventCode) return;" not in od \
            or "OnVerdictEvent(e.Sender, e.CustomData);" not in od:
        probs.append("the verdict event has no receiver of its own")
    hk = _body(code, r"static void Hook\s*\(")
    if hk is None or "EventReceived += OnVerdictEventData;" not in hk:
        probs.append("the verdict receiver is not registered")
    ov = _body(code, r"static void OnVerdictEvent\s*\(")
    if ov is None or "if (a == null || a.Length != 1 || !(a[0] is int)) return;" not in ov \
            or "if (v != 0 && v != 1) return;" not in ov:
        probs.append("a malformed verdict is accepted")
    if ov is None or "_nextValue = v;" not in ov or "_nextFrom = sender;" not in ov:
        probs.append("a received verdict is not held with its sender")
    mm = re.search(r"internal const byte VerdictEventCode = (\d+);", s)
    if mm is None:
        probs.append("no VerdictEventCode")
    else:
        v = int(mm.group(1))
        mine = re.search(r"private const byte EventCode = (\d+);", s)
        if (mine and int(mine.group(1)) == v) or v in _other_event_codes() or v >= 200:
            probs.append("the verdict event code %d is not free" % v)
    return probs


def check_entrant(s, f, m, p):
    code = _code(s)
    probs = []
    aj = _body(code, r"static void AdoptOnJoin\s*\(")
    if aj is None or "_awaitingEntry = true;" not in aj or "SetInForce(v == 1 ? 1 : 0," not in aj:
        probs.append("an entrant does not adopt the room value and wait for its first verdict")
    e = _body(code, r"static void EnsureVerdictRoom\s*\(")
    if e is None or "AdoptOnJoin();" not in e:
        probs.append("a new room does not adopt on join")
    rp = _body(code, r"static void OnRoomProps\s*\(")
    if rp is None:
        probs.append("no OnRoomProps")
    else:
        g = rp.find("if (!_awaitingEntry) return;")
        if g < 0 or rp.find("SetInForce(") < g:
            probs.append("a machine already on the boundary verdicts adopts a property update")
    ri = _body(code, r"static int ReadInForce\s*\(")
    if ri is None or "if (!(raw is int)) return -1;" not in ri or "return v == 0 || v == 1 ? v : -1;" not in ri:
        probs.append("a malformed room value is read as a verdict")
    ap = _body(code, r"static void ApplyAtBoundary\s*\(")
    if ap is None or "if (had) _awaitingEntry = false;" not in ap:
        probs.append("an entrant keeps adopting property updates after its first verdict")
    else:
        w = ap.find("else if (_awaitingEntry)")
        if w < 0 or ap.find("return;", w) < 0 or ap.find("return;", w) > ap.find("SetInForce("):
            probs.append("an entrant without a verdict applies 0 instead of waiting for the room value")
    cb = _body(_code(m), r"public void OnRoomPropertiesUpdate\s*\(")
    if cb is None or cb.count("PoisonSync.OnRoomProps(propertiesThatChanged)") != 1:
        probs.append("the room-properties callback does not reach OnRoomProps")
    return probs


def check_publish(s, f, m, p):
    body = _body(_code(s), r"static void PublishInForce\s*\(")
    if body is None:
        return ["no PublishInForce"]
    probs = []
    if "if (!LocalCapable()) return;" not in body:
        probs.append("an incapable machine writes the room value")
    if "if (local != null && local.ActorNumber == boundarySender) { WriteInForce(_inForce); return; }" not in body:
        probs.append("the boundary's sender does not publish the value it applied")
    if "if (!had && _inForce == 0 && ReadInForce(RoomInForceRaw()) == 1) WriteInForce(0);" not in body:
        probs.append("a stale 1 can outlive an incapable sender")
    return probs


def check_start(s, f, m, p):
    code = _code(s)
    probs = []
    body = _body(code, r"static void ResetAtGameStart\s*\(")
    if body is None:
        return ["no ResetAtGameStart"]
    if "_nextValue = -1;" not in body or "_awaitingEntry = false;" not in body or 'SetInForce(0, "");' not in body:
        probs.append("a game start does not reset to 0 and forget a held verdict")
    if "if (PhotonNetwork.IsMasterClient || ReadInForce(RoomInForceRaw()) == 1) WriteInForce(0);" not in body:
        probs.append("a game start does not reset the entrant value")
    sp = _body(code, r"class\s+PoisonWholeRoomStartPatch\b")
    if sp is None or "PoisonSync.ResetAtGameStart()" not in sp:
        probs.append("game start does not reset the verdict")
    if sp is None or "if (exception == null) PoisonSync.StartLive = true;" not in sp:
        probs.append("StartLive is not set only on attach")
    stg = _body(code, r"static void StageCapability\s*\(")
    if stg is None or "if (!PatchesLive || !VerdictPatchesLive)" not in stg:
        probs.append("a machine without every verdict patch advertises the capability")
    vl = _body(code, r"static bool VerdictPatchesLive\b")
    if vl is None or "return StartLive && PointBoundaryLive && RpcStampLive && VerdictSendLive && FirstPointLive;" not in vl:
        probs.append("VerdictPatchesLive does not name every patch the verdict rides on")
    return probs


def check_first_point(s, f, m, p):
    # The first point has no RPCA_NextRound before it: its carrier is the
    # master's first call-in after the game start, applied by the same rule.
    code = _code(s)
    probs = []
    send = _send_class(s)
    if send is None or "PoisonSync.IsFirstPointCallIn(__1)" not in send:
        probs.append("the first point's call-in does not carry a verdict")
    fc = _body(s, r"static bool IsFirstPointCallIn\s*\(")
    if fc is None or 'return _firstPointPending && method == "RPCA_CallInNewMapAndMovePlayers";' not in fc:
        probs.append("a call-in other than the first after a game start carries a verdict")
    nf = _body(code, r"static void NoteFirstCallIn\s*\(")
    if nf is None:
        return probs + ["no NoteFirstCallIn"]
    g = nf.find("if (!_firstPointPending) return;")
    t = nf.find("if (view == null || !PoisonRpcStampPatch.TrySenderFor(view.ViewID, out sender)) return;")
    c = nf.find("_firstPointPending = false;")
    a = nf.find("ApplyAtBoundary(sender);")
    if g < 0 or t < g or c < t or a < c:
        probs.append("the first call-in is not applied by its PUN sender, once (a local call must leave it pending)")
    ab = _body(code, r"static void ApplyAtBoundary\s*\(")
    if ab is None or "_firstPointPending = false;" not in ab:
        probs.append("a boundary does not end the first-point window (a later stamped call-in would apply 0 on one machine)")
    rs = _body(code, r"static void ResetAtGameStart\s*\(")
    if rs is None or "_firstPointPending = true;" not in rs:
        probs.append("a game start does not wait for its first call-in")
    rv = _body(code, r"static void ResetVerdict\s*\(")
    if rv is None or "_firstPointPending = false;" not in rv:
        probs.append("a room edge keeps a pending first point")
    if '[HarmonyPatch(typeof(MapManager), "RPCA_CallInNewMapAndMovePlayers")]\n    internal static class PoisonFirstPointPatch' not in s:
        probs.append("PoisonFirstPointPatch is not on MapManager.RPCA_CallInNewMapAndMovePlayers")
    cls = _body(code, r"class\s+PoisonFirstPointPatch\b")
    if cls is None:
        return probs + ["no PoisonFirstPointPatch"]
    if "[HarmonyPostfix]" not in cls or "[HarmonyPrefix]" in cls or "return false" in cls:
        probs.append("the first-point hook is not a postfix (FfaLate_CallInHold_Patch's prefix can skip a prefix)")
    if "HookGuard.Run(() => PoisonSync.NoteFirstCallIn(__instance));" not in cls:
        probs.append("the first-point hook does not apply the verdict")
    if "if (exception == null) PoisonSync.FirstPointLive = true;" not in cls:
        probs.append("FirstPointLive is not set only on attach")
    vl = _body(code, r"static bool VerdictPatchesLive\b")
    if vl is None or "&& FirstPointLive;" not in vl:
        probs.append("a machine without the first-point hook advertises the capability")
    return probs


def check_reset(s, f, m, p):
    code, mc = _code(s), _code(m)
    probs = []
    ex = _body(code, r"static void ResetForRoomExit\s*\(")
    if ex is None or ex.count("ResetVerdict();") != 1:
        probs.append("the polled room exit does not reset the verdict")
    rv = _body(code, r"static void ResetVerdict\s*\(")
    if rv is None or "_inForce = 0;" not in rv or "_nextValue = -1;" not in rv or "_nextFrom = -1;" not in rv \
            or "_awaitingEntry = false;" not in rv:
        probs.append("the reset keeps a verdict")
    for rx, name in ((r"public void OnLeftRoom\s*\(\s*\)", "OnLeftRoom"),
                     (r"public void OnDisconnected\s*\(", "OnDisconnected"),
                     (r"public void OnJoinedRoom\s*\(\s*\)", "OnJoinedRoom")):
        b = _body(mc, rx)
        if b is None or b.count("PoisonSync.ResetVerdict();") != 1:
            probs.append("%s does not reset the verdict once" % name)
    d = _body(mc, r"public void OnDisconnected\s*\(")
    if d is not None:
        r = d.find("return;")
        if r >= 0 and d.find("PoisonSync.ResetVerdict();") > r:
            probs.append("OnDisconnected resets after an early return")
    return probs


def check_v3(s, f, m, p):
    code = _code(s)
    probs = []
    on = _body(code, r"static bool V3On\s*\(")
    if on is None or 'if (!RoomVerdictOn()) { why = ""; return false; }' not in on \
            or on.find("RoomVerdictOn()") > on.find("_act.Evaluate("):
        probs.append("v3 activates without the published verdict")
    if "if (!PhotonNetwork.IsMasterClient || _epochBroken || !V3PatchesLive || !RoomVerdictOn()) return;" not in code:
        probs.append("the master offers v3 without the published verdict")
    if "bool ack = !_epochBroken && V3PatchesLive && RoomVerdictOn() && _act.ShouldAck(" not in code:
        probs.append("a machine acknowledges v3 without the published verdict")
    return probs


def check_readers(s, f, m, p):
    code, fc = _code(s), _code(f)
    probs = []
    if code.count("CapableVictim(") != 3:   # the definition, the echo path, the scheduler
        probs.append("PoisonSync has %d CapableVictim( sites (want 3)" % code.count("CapableVictim("))
    if "if (!CapableVictim(view)) return;" not in code:
        probs.append("an echo for an incapable victim is accepted")
    if "if (!PoisonSync.CapableVictim(view)) return true;" not in code:
        probs.append("vanilla does not run for an incapable victim")
    g = fc.find("if (!PoisonSync.RoomVerdictOn() || !PoisonSync.OwnerHasGhost(ghostView)) return;")
    c = fc.find("PoisonSync.CapableVictim(")
    if g < 0 or c < 0 or g > c:
        probs.append("the ghost fallback acts without the verdict and its owner's ghost capability")
    return probs


def check_ghost_cap(s, f, m, p):
    code, fc = _code(s), _code(f)
    probs = []
    if '"cr_pghost1"' not in s or '"cr_pghost1"' not in p:
        probs.append("cr_pghost1 is not declared and listed in PeerBuildCore")
    if "{ GhostCapabilityProp, GhostLive ? CapabilityValue : 0 }" not in code:
        probs.append("cr_pghost1 is staged without the patch attached")
    if "{ GhostCapabilityProp, 0 }" not in code:
        probs.append("cr_pghost1 is not revoked with the capability")
    if "if (exception == null) PoisonSync.GhostLive = true;" not in fc:
        probs.append("GhostLive is not set only on attach")
    return probs


CHECKS = {
    "gate": check_gate, "verdict_on": check_verdict_on, "census": check_census,
    "cap_key": check_cap_key, "send": check_send, "order": check_order, "judge": check_judge,
    "apply": check_apply, "boundary": check_boundary, "event": check_event,
    "entrant": check_entrant, "publish": check_publish, "start": check_start,
    "reset": check_reset, "v3": check_v3, "readers": check_readers, "ghost_cap": check_ghost_cap,
    "first_point": check_first_point,
}

FILES = {"s": SYNC, "f": PLUGIN / "VanillaFixes.cs", "m": PLUGIN / "Plugin.cs", "p": PLUGIN / "PeerBuildCore.cs"}

# Behaviour mutants: (check, file key, old, new); the old text occurs once.
MUTANTS = [
    ("gate", "s", "                if (!RoomVerdictOn()) return false;\n", ""),
    ("verdict_on", "s", "                return _inForce == 1;\n", "                return true;\n"),
    ("census", "s", "                    if (list[i] == null) return null;\n", "                    if (list[i] == null) continue;\n"),
    ("census", "s", "            catch { return null; }\n            return keep;", "            catch { return keep; }\n            return keep;"),
    ("census", "s", "&& p.CustomProperties.TryGetValue(CapabilityProp, out v) && v is int && (int)v == CapabilityValue;\n        }\n\n        private static bool LocalCapable",
     "&& (!p.CustomProperties.TryGetValue(CapabilityProp, out v) || (v is int && (int)v == CapabilityValue));\n        }\n\n        private static bool LocalCapable"),
    ("census", "s", "                    if (!ok) all = false;\n", ""),
    ("cap_key", "s", '"cr_pois4";   // bug 472 r3', '"cr_pois2";   // bug 472 r3'),
    ("cap_key", "p", '"cr_pois3", "cr_pois4"', '"cr_pois2", "cr_pois3"'),
    ("send", "s", 'HookGuard.Run(() => { if (__1 == "RPCA_NextRound" || PoisonSync.IsFirstPointCallIn(__1)) PoisonSync.SendVerdictBeforeBoundary(); });',
     "HookGuard.Run(() => { PoisonSync.SendVerdictBeforeBoundary(); });"),
    ("send", "s", "            if (exception == null) PoisonSync.VerdictSendLive = true;\n", "            PoisonSync.VerdictSendLive = true;\n"),
    ("order", "s", "        [HarmonyPrefix]\n        private static void Prefix(string __1)",
     "        [HarmonyPostfix]\n        private static void Postfix(string __1)"),
    ("judge", "s", "                int v = JudgeAllCapable(out detail) ? 1 : 0;\n",
     "                JudgeAllCapable(out detail);\n                int v = 1;\n"),
    ("judge", "s", "                _nextValue = sent ? v : 0;\n", "                _nextValue = v;\n"),
    ("judge", "s", "new RaiseEventOptions { Receivers = ReceiverGroup.Others }, SendOptions.SendReliable);",
     "new RaiseEventOptions { Receivers = ReceiverGroup.Others }, SendOptions.SendUnreliable);"),
    ("apply", "s", "bool had = _nextValue >= 0 && boundarySender >= 0 && _nextFrom == boundarySender;",
     "bool had = _nextValue >= 0;"),
    ("apply", "s", "                int v = had ? _nextValue : 0;\n", "                int v = had ? _nextValue : _inForce;\n"),
    ("apply", "s", "                _nextValue = -1;\n                _nextFrom = -1;\n                _firstPointPending = false;",
     "                _firstPointPending = false;"),
    ("boundary", "s", "            ApplyAtBoundary(boundarySender);\n", ""),
    ("boundary", "s", "sender = _cur.Has && _cur.View == viewId ? _cur.Sender : -1;", "sender = _cur.Sender;"),
    ("event", "s", "                if (v != 0 && v != 1) return;\n", ""),
    ("event", "s", "internal const byte VerdictEventCode = 48;", "internal const byte VerdictEventCode = 49;"),
    ("event", "s", "                PhotonNetwork.NetworkingClient.EventReceived += OnVerdictEventData;   // bug 472\n", ""),
    ("entrant", "s", "                if (!_awaitingEntry) return;\n", ""),
    ("entrant", "s", "            _awaitingEntry = true;\n", ""),
    ("apply", "s", "                PublishInForce(boundarySender, had);\n", ""),
    ("publish", "s", "{ WriteInForce(_inForce); return; }", "{ return; }"),
    ("start", "s", '                SetInForce(0, "game-start");\n', ""),
    ("start", "s", "if (!PatchesLive || !VerdictPatchesLive)", "if (!PatchesLive)"),
    ("start", "s", "return StartLive && PointBoundaryLive && RpcStampLive && VerdictSendLive && FirstPointLive;",
     "return StartLive && RpcStampLive && VerdictSendLive && FirstPointLive;"),
    ("first_point", "s", 'if (__1 == "RPCA_NextRound" || PoisonSync.IsFirstPointCallIn(__1))', 'if (__1 == "RPCA_NextRound")'),
    ("first_point", "s", 'return _firstPointPending && method == "RPCA_CallInNewMapAndMovePlayers";',
     'return method == "RPCA_CallInNewMapAndMovePlayers";'),
    ("first_point", "s", "                if (view == null || !PoisonRpcStampPatch.TrySenderFor(view.ViewID, out sender)) return;\n"
                         "                _firstPointPending = false;\n",
     "                _firstPointPending = false;\n"
     "                if (view == null || !PoisonRpcStampPatch.TrySenderFor(view.ViewID, out sender)) return;\n"),
    ("first_point", "s", "                ApplyAtBoundary(sender);\n", "                ApplyAtBoundary(-1);\n"),
    ("first_point", "s", "                _awaitingEntry = false;\n                _firstPointPending = true;\n",
     "                _awaitingEntry = false;\n"),
    ("first_point", "s", "            _awaitingEntry = false;\n            _firstPointPending = false;\n",
     "            _awaitingEntry = false;\n"),
    ("first_point", "s", "        [HarmonyPostfix]\n        private static void After(MapManager __instance)",
     "        [HarmonyPrefix]\n        private static void After(MapManager __instance)"),
    ("first_point", "s", "            if (exception == null) PoisonSync.FirstPointLive = true;\n",
     "            PoisonSync.FirstPointLive = true;\n"),
    ("first_point", "s", "&& VerdictSendLive && FirstPointLive; }", "&& VerdictSendLive; }"),
    ("first_point", "s", "                _firstPointPending = false;   // every boundary ends the first-point window\n", ""),
    ("reset", "s", "                ResetVerdict();   // bug 472: the next room's verdict is read afresh\n", ""),
    ("reset", "s", "            _inForce = 0;\n            _nextValue = -1;\n", "            _nextValue = -1;\n"),
    ("reset", "m", "            try { PoisonSync.ResetVerdict(); } catch { }   // bug 472: every room edge; the room's verdict is adopted on the next read\n", ""),
    ("v3", "s", '                if (!RoomVerdictOn()) { why = "room-verdict"; return false; }   // bug 472\n', ""),
    ("v3", "s", "|| !V3PatchesLive || !RoomVerdictOn()) return;   // bug 472", "|| !V3PatchesLive) return;   // bug 472"),
    ("v3", "s", "V3PatchesLive && RoomVerdictOn() && _act.ShouldAck(", "V3PatchesLive && _act.ShouldAck("),
    ("readers", "s", "if (!PoisonSync.CapableVictim(view)) return true;", "if (!PoisonSync.CapableVictim(view)) return false;"),
    ("readers", "f", "if (!PoisonSync.RoomVerdictOn() || !PoisonSync.OwnerHasGhost(ghostView)) return;",
     "if (!PoisonSync.RoomVerdictOn()) return;"),
    ("ghost_cap", "s", "{ GhostCapabilityProp, GhostLive ? CapabilityValue : 0 }", "{ GhostCapabilityProp, CapabilityValue }"),
]


def _srcs(override=None):
    out = {k: _read(v) for k, v in FILES.items()}
    if override:
        out[override[0]] = override[1]
    return out


def test_checks_pass_on_the_tree():
    srcs = _srcs()
    for key, fn in CHECKS.items():
        probs = fn(srcs["s"], srcs["f"], srcs["m"], srcs["p"])
        assert probs == [], "%s: %s" % (key, probs)


def test_mutants_fail():
    assert {k for k, _, _, _ in MUTANTS} == set(CHECKS)
    base = _srcs()
    for key, fk, old, new in MUTANTS:
        assert base[fk].count(old) == 1, "mutant %s: its anchor occurs %d times: %r" % (key, base[fk].count(old), old[:50])
        srcs = _srcs((fk, base[fk].replace(old, new)))
        assert CHECKS[key](srcs["s"], srcs["f"], srcs["m"], srcs["p"]) != [], "mutant %s survived: %r" % (key, old[:50])
