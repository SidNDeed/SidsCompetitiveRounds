"""Client source checks for bug 429 (lane fix429-1211): one Phoenix death
admitted, and one revive completed, per life, under a whole-room capability
gate; plus the ungated bug-401 diagnostic.

Each check is a function from source text to a list of problems, and
test_mutants_fail applies one textual mutation per check and requires that
check to report a problem.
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


def check_admit(src):
    body = _body(_code(src), r"static bool Admit\s*\(")
    if body is None:
        return ["no Admit"]
    probs = []
    g = body.find("if (Active())")
    if g < 0:
        return ["the duplicate test is not under the whole-room gate"]
    gated = _body(body[g:], r"if \(Active\(\)\)")
    if "if (hh.isRespawning) why =" not in gated:
        probs.append("a copy for a body still respawning is admitted")
    if "since >= 0 && since < DuplicateWindowMs" not in gated:
        probs.append("a copy sent within the window of the admitted death is admitted")
    if "return false;" not in gated:
        probs.append("a duplicate does not skip vanilla's body")
    tail = body[body.find(gated, g) + len(gated):]
    if "_serial[pid] = n + 1;" not in tail:
        probs.append("an admitted death gets no new serial")
    return probs


def check_window(src):
    m = re.search(r"internal const int DuplicateWindowMs = (\d+);", src)
    if not m:
        return ["no DuplicateWindowMs"]
    v = int(m.group(1))
    # Below vanilla's 2.53 s charge, or a genuine next death is refused.
    return [] if 0 < v < 2530 else ["DuplicateWindowMs %d is not inside (0, 2530)" % v]


def check_prefix(src):
    cls = _body(_code(src), r"class\s+PhoenixLifeAdmitPatch\b")
    if cls is None:
        return ["no PhoenixLifeAdmitPatch"]
    probs = []
    if "try { return PhoenixLifeGuard.Admit(__instance); }" not in cls:
        probs.append("the prefix does not return Admit's decision")
    if "[HarmonyPriority(Priority.First)]" not in cls:
        probs.append("the admission prefix is not first")
    if not re.search(r'\[HarmonyPatch\(typeof\(HealthHandler\), "RPCA_Die_Phoenix"\)\]\s*internal static class PhoenixLifeAdmitPatch', src):
        probs.append("the admission patch is not on RPCA_Die_Phoenix")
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


def check_quorum(src):
    body = _body(_code(src), r"static bool AllFightersCapable\s*\(")
    if body is None:
        return ["no AllFightersCapable"]
    probs = []
    if "if (fighterCount == 0) return false;" not in body:
        probs.append("an empty fighter list does not fail closed")
    if "IsSpectatorReplicated(" not in body:
        probs.append("the quorum does not use the replicated spectator role")
    return probs


def check_latch(src):
    code = _code(src)
    probs = []
    st = _body(code, r"class\s+PhoenixLifeStartPatch\b")
    if st is None or "PhoenixLifeGuard.Latch(" not in st:
        probs.append("the gate is not latched at game start")
    bd = _body(code, r"class\s+PhoenixLifeBoundaryPatch\b")
    if bd is None or "PhoenixLifeGuard.Latch(" not in bd:
        probs.append("the gate is not latched at the point boundary")
    act = _body(code, r"static bool Active\s*\(")
    if act is None or "if (_latchedOnce) return _latched;" not in act:
        probs.append("Active does not read the latched decision")
    return probs


def check_wiring(main_src, fixes_src, peer_src):
    m, f, p = _code(main_src), _code(fixes_src), _code(peer_src)
    probs = []
    for needle in ("PhoenixLifeGuard.StageCapability(", "PhoenixLifeGuard.RevokeCapability()",
                   "PhoenixLifeGuard.ResetForRoomChange()"):
        if m.count(needle) != 1:
            probs.append("Plugin.cs: %s occurs %d times (want 1)" % (needle, m.count(needle)))
    if f.count("PhoenixLifeGuard.StageCapability(") != 1:
        probs.append("VanillaFixes.cs: no pre-join stage")
    if '"cr_phx1"' not in peer_src:
        probs.append("PeerBuildCore.ValueKeys lacks cr_phx1")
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
    "admit": ((GUARD,), check_admit),
    "window": ((GUARD,), check_window),
    "prefix": ((GUARD,), check_prefix),
    "complete": ((GUARD,), check_complete),
    "saferespawn": ((FIXES,), check_saferespawn),
    "quorum": ((GUARD,), check_quorum),
    "latch": ((GUARD,), check_latch),
    "wiring": ((MAIN, FIXES, PEER), check_wiring),
    "diag401": ((FIXES, GUARD), check_diag401),
}

# One mutation per check: (file, old, new), the old text occurring once.
MUTANTS = {
    "admit": (GUARD, 'if (hh.isRespawning) why = "body still respawning";', ""),
    "window": (GUARD, "internal const int DuplicateWindowMs = 2000;", "internal const int DuplicateWindowMs = 3000;"),
    "prefix": (GUARD, "try { return PhoenixLifeGuard.Admit(__instance); }",
               "try { PhoenixLifeGuard.Admit(__instance); return true; }"),
    "complete": (GUARD, 'if (serial != CurrentSerial(pid)) why = "a later death was admitted";\n                else ', ""),
    "saferespawn": (FIXES, "            if (!PhoenixLifeGuard.MayComplete(playerIDToRevive, lifeSerial, target.data.healthHandler))\n                yield break;\n", ""),
    "quorum": (GUARD, "if (fighterCount == 0) return false;", "if (fighterCount == 0) return true;"),
    "latch": (GUARD, '                    PhoenixLifeGuard.Latch("point-boundary");\n', "                    { }\n"),
    "wiring": (MAIN, "            try { PhoenixLifeGuard.ResetForRoomChange(); } catch { }\n", ""),
    "diag401": (FIXES, "                PhoenixLifeGuard.NoteRevived(target);   // bug 401 diagnostic, no behaviour\n", ""),
}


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
    assert set(MUTANTS) == set(CHECKS)
    for key, (path, old, new) in MUTANTS.items():
        assert path in CHECKS[key][0], "mutant %s edits a file its check does not read" % key
        src = _read(path)
        assert src.count(old) == 1, "mutant %s: its anchor occurs %d times" % (key, src.count(old))
        assert _run(key, (path, src.replace(old, new))) != [], "mutant %s survived its check" % key
