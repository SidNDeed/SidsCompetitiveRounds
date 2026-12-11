"""Client source checks for bug 472 (lane fix472-1211, review r2).

The damage-over-time protocol replaced vanilla for a modded victim even when
another fighter in the room did not run the mod. The fix gates CapableVictim,
v3 activation, its offer and its acknowledgement, and the ghost fallback on
ONE published room verdict (cr_pois_v): the capable master, or the lowest
capable stand-in, judges every fighter at game start and at each point
boundary and publishes a pending verdict keyed by that boundary; every
machine applies it at the NEXT boundary, at its own receipt of that RPC.
An entrant adopts the verdict in force on join; a game start resets to 0.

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
    return probs


def check_key(s, f, m, p):
    body = _body(_code(s), r"static void ApplyAndPublish\s*\(")
    if body is None:
        return ["no ApplyAndPublish"]
    probs = []
    if "if (_seen.Valid && _seen.Key != key) use = _seen;" not in body:
        probs.append("a pending is applied without the key test, or not at all")
    if "else if (_seenPrev.Valid && _seenPrev.Key != key) use = _seenPrev;" not in body:
        probs.append("an early publication of this boundary hides the previous pending")
    k = body.find("if (use.Valid) SetInForce(use.Pending,")
    w = body.find('else Plugin.Log.LogWarning("')
    if k < 0 or w < k:
        probs.append("a miss does not keep the verdict in force with a log line")
    elif "SetInForce(" in body[w:body.find(";", w)]:
        probs.append("a miss changes the verdict")
    return probs


def check_entrant(s, f, m, p):
    code = _code(s)
    probs = []
    body = _body(code, r"static void AdoptOnJoin\s*\(")
    if body is None:
        return ["no AdoptOnJoin"]
    if "_seen = v;" not in body:
        probs.append("an entrant does not keep the room's pending for the next boundary")
    if "SetInForce(v.InForce," not in body:
        probs.append("an entrant does not adopt the verdict in force")
    e = _body(code, r"static void EnsureVerdictRoom\s*\(")
    if e is None or "AdoptOnJoin();" not in e:
        probs.append("a new room does not adopt on join")
    return probs


def check_start(s, f, m, p):
    code = _code(s)
    probs = []
    body = _body(code, r"static void ApplyAndPublish\s*\(")
    if body is None:
        return ["no ApplyAndPublish"]
    st = _between(body, r'if \(why == ""\)', r"\belse\b")
    if st is None or "_seen = default(Verdict);" not in st or "_seenPrev = default(Verdict);" not in st \
            or 'SetInForce(0, "");' not in st:
        probs.append("a game start does not reset the verdict to 0 and forget older pendings")
    sp = _body(code, r"class\s+PoisonWholeRoomStartPatch\b")
    if sp is None or "PoisonSync.ApplyAndPublish(" not in sp:
        probs.append("game start does not publish")
    if 'PoisonSync.ApplyAndPublish("start", "game-start")' not in s:
        probs.append("the start publication is not keyed start")
    stg = _body(code, r"static void StageCapability\s*\(")
    if stg is None or "if (!PatchesLive || !StartLive)" not in stg:
        probs.append("a machine without the game-start reset advertises cr_pois2")
    if sp is None or "if (exception == null) PoisonSync.StartLive = true;" not in sp:
        probs.append("StartLive is not set only on attach")
    return probs


def check_publish(s, f, m, p):
    body = _body(_code(s), r"static void PublishIfPublisher\s*\(")
    if body is None:
        return ["no PublishIfPublisher"]
    probs = []
    if "if (local == null || !HasCap(local)) return;" not in body:
        probs.append("an incapable machine publishes")
    if "bool publisher = PhotonNetwork.IsMasterClient;" not in body \
            or "if (!publisher && !HasCap(PhotonNetwork.MasterClient))" not in body \
            or "publisher = low == local.ActorNumber;" not in body:
        probs.append("the publisher is not the capable master or the lowest capable stand-in")
    if "SetInForce(" in body:
        probs.append("the publisher adopts its own write locally")
    return probs


def check_props(s, f, m, p):
    probs = []
    body = _body(_code(s), r"static void OnRoomProps\s*\(")
    if body is None:
        return ["no OnRoomProps"]
    if "SetInForce(" in body or "_inForce" in body:
        probs.append("a property arrival changes the verdict in force")
    cb = _body(_code(m), r"public void OnRoomPropertiesUpdate\s*\(")
    if cb is None or cb.count("PoisonSync.OnRoomProps(propertiesThatChanged)") != 1:
        probs.append("the room-properties callback does not feed the pending")
    return probs


def check_boundary(s, f, m, p):
    code = _code(s)
    probs = []
    nb = _body(code, r"static void NotePointBoundary\s*\(")
    if nb is None or nb.count("ApplyAndPublish(boundaryKey,") != 1:
        probs.append("the point boundary does not apply and publish once")
    pt = _body(code, r"class\s+PoisonPointBoundaryPatch\b")
    if pt is None or "int __0, int __1, int __2, int __3, int __4, int __5" not in pt \
            or "PoisonSync.NotePointBoundary(__instance, key)" not in pt:
        probs.append("the boundary is not keyed by its six arguments")
    return probs


def check_reset(s, f, m, p):
    code, mc = _code(s), _code(m)
    probs = []
    ex = _body(code, r"static void ResetForRoomExit\s*\(")
    if ex is None or ex.count("ResetVerdict();") != 1:
        probs.append("the polled room exit does not reset the verdict")
    rv = _body(code, r"static void ResetVerdict\s*\(")
    if rv is None or "_inForce = 0;" not in rv or "_seen = default(Verdict);" not in rv:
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
        probs.append("cr_pghost1 is not revoked with cr_pois2")
    if "if (exception == null) PoisonSync.GhostLive = true;" not in fc:
        probs.append("GhostLive is not set only on attach")
    return probs


CHECKS = {
    "gate": check_gate, "verdict_on": check_verdict_on, "census": check_census,
    "key": check_key, "entrant": check_entrant, "start": check_start,
    "publish": check_publish, "props": check_props, "boundary": check_boundary,
    "reset": check_reset, "v3": check_v3, "readers": check_readers, "ghost_cap": check_ghost_cap,
}

FILES = {"s": SYNC, "f": PLUGIN / "VanillaFixes.cs", "m": PLUGIN / "Plugin.cs", "p": PLUGIN / "PeerBuildCore.cs"}

# Behaviour mutants: (check, file key, old, new); the old text occurs once.
MUTANTS = [
    ("gate", "s", "                if (!RoomVerdictOn()) return false;\n", ""),
    ("verdict_on", "s", "                return _inForce == 1;\n", "                return true;\n"),
    ("census", "s", "                    if (list[i] == null) return null;\n", "                    if (list[i] == null) continue;\n"),
    ("census", "s", "            catch { return null; }\n            return keep;", "            catch { return keep; }\n            return keep;"),
    ("census", "s", "&& p.CustomProperties.TryGetValue(CapabilityProp, out v) && v is int && (int)v == CapabilityValue;",
     "&& (!p.CustomProperties.TryGetValue(CapabilityProp, out v) || (v is int && (int)v == CapabilityValue));"),
    ("key", "s", "if (_seen.Valid && _seen.Key != key) use = _seen;", "if (_seen.Valid) use = _seen;"),
    ("key", "s", '                    else Plugin.Log.LogWarning("[POISON-CAP] no pending verdict seen at "',
     '                    else { SetInForce(0, "miss"); } if (false) Plugin.Log.LogWarning("[POISON-CAP] no pending verdict seen at "'),
    ("entrant", "s", "            if (!v.Valid) return;\n            _seen = v;\n", "            if (!v.Valid) return;\n"),
    ("start", "s", '                    SetInForce(0, "game-start");\n', ""),
    ("start", "s", "if (!PatchesLive || !StartLive)", "if (!PatchesLive)"),
    ("publish", "s", "                publisher = low == local.ActorNumber;\n", "                publisher = true;\n"),
    ("props", "s", "                if (_seen.Valid && _seen.Key != v.Key) _seenPrev = _seen;\n                _seen = v;\n",
     "                if (_seen.Valid && _seen.Key != v.Key) _seenPrev = _seen;\n                _seen = v;\n                SetInForce(v.Pending, \"arrival\");\n"),
    ("boundary", "s", '            ApplyAndPublish(boundaryKey, "point-boundary");   // bug 472: the verdict for the next point\n', ""),
    ("reset", "s", "                ResetVerdict();   // bug 472: the next room's verdict is read afresh\n", ""),
    ("reset", "s", "            _inForce = 0;\n            _seen = default(Verdict);\n", "            _seen = default(Verdict);\n"),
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
