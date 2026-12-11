"""Client source checks for bug 465 (lane fix465-1211): the Radiance wave's
target test reads the candidate's own dead flag, outside FFA, under a
whole-room capability gate; line of sight, the band, one hit per wave and
the damage formula stay vanilla's; plus the ungated owner-side miss line.

Each check is a function from source text to a list of problems, and
test_mutants_fail applies one textual mutation per check and requires that
check to report a problem.
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "plugin"
FIX = PLUGIN / "RadianceTargetFix.cs"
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


def _closest(src):
    return _body(_code(src), r"static Player ClosestLiveVisibleOpponent\s*\(")


def _prefix(src):
    cls = _body(_code(src), r"class\s+RadianceTargetPatch\b")
    return _body(cls, r"static bool Prefix\s*\(") if cls else None


def check_liveness(src):
    b = _closest(src)
    if b is None:
        return ["no ClosestLiveVisibleOpponent"]
    probs = []
    if "if (p == null || p.data == null || p.data.dead) continue;" not in b:
        probs.append("the candidate's own dead flag is not tested")
    if "pm.GetPlayersInTeam(pm.GetOtherTeam(owner.TeamID))" not in b:
        probs.append("the candidates are not the owner's other team")
    return probs


def check_vision(src):
    b = _closest(src) or ""
    return [] if "if (pm.CanSeePlayer(centre, p).canSee && d < best)" in b else ["line of sight is not vanilla's test"]


def check_ffa_first(src):
    p = _prefix(src)
    if p is None:
        return ["no Prefix"]
    i = p.find("if (FfaMode.EngineActive()) return true;")
    j = p.find("RadianceTargetFix.ShouldApply()")
    return [] if 0 <= i < j else ["FFA's own replacement is not left to decide first"]


def check_gate(src):
    p = _prefix(src) or ""
    return [] if "if (!RadianceTargetFix.ShouldApply()) return true;" in p else ["the replacement runs without the whole-room gate"]


def check_one_hit(src):
    p = _prefix(src) or ""
    i = p.find("__instance.done = true;")
    j = p.find("CallTakeDamage(")
    return [] if 0 <= i < j else ["the wave is not spent before its one hit"]


def check_band(src):
    probs = []
    if "internal const float Band = 2f;" not in src:
        probs.append("the band is not vanilla's 2")
    p = _prefix(src) or ""
    if "d < radius + RadianceTargetFix.Band && d > radius - RadianceTargetFix.Band" not in p:
        probs.append("the band test is not vanilla's")
    return probs


def check_formula(src):
    p = _prefix(src) or ""
    probs = []
    if "CallTakeDamage(__instance.dmg * scale * dir, target.transform.position, null, __instance.owner);" not in p:
        probs.append("the damage call is not vanilla's")
    if "CallTakeForce(__instance.knockback * scale * dir);" not in p:
        probs.append("the knockback call is not vanilla's")
    return probs


def check_target(src):
    probs = []
    if not re.search(r'\[HarmonyPatch\(typeof\(LineRangeEffect\), "Update"\)\]\s*internal static class RadianceTargetPatch', src):
        probs.append("the replacement is not on LineRangeEffect.Update")
    if "GetClosestPlayerInTeam\")" in src:
        probs.append("GetClosestPlayerInTeam is patched: its other callers would change")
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


def check_diag(src):
    code = _code(src)
    probs = []
    cls = _body(code, r"class\s+RadianceTargetPatch\b") or ""
    post = _body(cls, r"static void Postfix\s*\(") or ""
    if "RadianceTargetFix.ObserveWave(__instance);" not in post or "if (FfaMode.EngineActive()) return;" not in post:
        probs.append("the miss line is not written outside FFA")
    ob = _body(code, r"static void ObserveWave\s*\(") or ""
    if "!(prev > 0f && sep < 0f)" not in ob or "if (spentThisFrame || w.Logged.Contains(pid)) continue;" not in ob:
        probs.append("the miss line is not one per crossing without a hit")
    return probs


def check_taken(src):
    """Review r1: once the replacement has taken the wave, every exit returns
    false (no target, out of band, a hit, a fault while hitting); only the
    setup paths before it return true."""
    p = _prefix(src) or ""
    probs = []
    t = p.find("target = RadianceTargetFix.ClosestLiveVisibleOpponent(__instance);")
    if t < 0:
        return ["no target choice"]
    after = p[p.find("}", p.find("catch (Exception ex)", t)) + 1:]
    if "if (target == null) return false;" not in after:
        probs.append("no target hands the frame back to vanilla")
    if "return true;" in after:
        probs.append("an exit after the wave is taken returns true")
    if not after.rstrip().rstrip("}").rstrip().endswith("return false;"):
        probs.append("the replacement does not end by returning false")
    return probs


def check_diag_budget(src):
    ob = _body(_code(src), r"static void ObserveWave\s*\(") or ""
    g = ob.find("if (!VanillaFixSupport.TryReserveDiag(MissKey, 12)) return;")
    w = ob.find("VanillaFixSupport.WriteReservedDiag(")
    k = ob.find("Blocker(pm, centre, p)")
    if g < 0 or not (g < w < k):
        return ["the budget is not tested before the line is built and the ray cast"]
    return [] if "DiagLimited(MissKey" not in ob else ["the line still goes through DiagLimited"]


def check_wiring(main_src, fixes_src, peer_src):
    m, f = _code(main_src), _code(fixes_src)
    probs = []
    for needle in ("RadianceTargetFix.StageCapability(", "RadianceTargetFix.RevokeCapability()",
                   "RadianceTargetFix.ResetForRoomChange()"):
        if m.count(needle) != 1:
            probs.append("Plugin.cs: %s occurs %d times (want 1)" % (needle, m.count(needle)))
    if f.count("RadianceTargetFix.StageCapability(") != 1:
        probs.append("VanillaFixes.cs: no pre-join stage")
    if '"cr_rad1"' not in peer_src:
        probs.append("PeerBuildCore.ValueKeys lacks cr_rad1")
    return probs


CHECKS = {
    "liveness": ((FIX,), check_liveness),
    "vision": ((FIX,), check_vision),
    "ffa_first": ((FIX,), check_ffa_first),
    "gate": ((FIX,), check_gate),
    "one_hit": ((FIX,), check_one_hit),
    "band": ((FIX,), check_band),
    "formula": ((FIX,), check_formula),
    "target": ((FIX,), check_target),
    "quorum": ((FIX,), check_quorum),
    "diag": ((FIX,), check_diag),
    "taken": ((FIX,), check_taken),
    "diag_budget": ((FIX,), check_diag_budget),
    "wiring": ((MAIN, FIXES, PEER), check_wiring),
}

# One mutation per check: (file, old, new), the old text occurring once.
MUTANTS = {
    "liveness": (FIX, "if (p == null || p.data == null || p.data.dead) continue;", "if (p == null || p.data == null) continue;"),
    "vision": (FIX, "if (pm.CanSeePlayer(centre, p).canSee && d < best)", "if (d < best)"),
    "ffa_first": (FIX, "                if (FfaMode.EngineActive()) return true;\n                if (__instance == null", "                if (__instance == null"),
    "gate": (FIX, "if (!RadianceTargetFix.ShouldApply()) return true;", ""),
    "one_hit": (FIX, "                    __instance.done = true;\n", ""),
    "band": (FIX, "internal const float Band = 2f;", "internal const float Band = 3f;"),
    "formula": (FIX, "target.transform.position, null, __instance.owner);", "target.transform.position, null, null);"),
    "target": (FIX, '[HarmonyPatch(typeof(LineRangeEffect), "Update")]\n    internal static class RadianceTargetPatch',
               '[HarmonyPatch(typeof(PlayerManager), "GetClosestPlayerInTeam")]\n    internal static class RadianceTargetPatch'),
    "quorum": (FIX, "if (fighterCount == 0) return false;", "if (fighterCount == 0) return true;"),
    "diag": (FIX, "                RadianceTargetFix.ObserveWave(__instance);\n", ""),
    "taken": (FIX, "if (target == null) return false;", "if (target == null) return true;"),
    "diag_budget": (FIX, "                if (!VanillaFixSupport.TryReserveDiag(MissKey, 12)) return;\n", ""),
    "wiring": (MAIN, "            try { RadianceTargetFix.ResetForRoomChange(); } catch { }\n", ""),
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
