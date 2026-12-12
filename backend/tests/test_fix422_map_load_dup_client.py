"""Client source checks for bug 422 (lane fix422-1211): a run of
MapManager.OnLevelFinishedLoading for the scene that is already current is
skipped, so two loads started in one frame each keep one run of the handler.

Each check is a function from source text to a list of problems, and
test_mutants_fail applies behaviour mutations and requires the named check
to report a problem for every one. The harness cannot start two loads in one
frame (no Unity runtime here); the live signal is a [MAPLOAD-DUP] line
followed by a CALL IN line in a player's log.
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "plugin"
GUARD = PLUGIN / "MapLoadDuplicateGuard.cs"
MARKER = "[MAPLOAD-DUP]"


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


def _squash(s):
    return re.sub(r"\s+", " ", s).strip()


def check_target(src):
    """The patch targets the private instance handler by name AND signature,
    and throws when it is missing, so the per-class loop logs the failure."""
    probs = []
    raw = _squash(src)
    if '[HarmonyPatch] internal static class MapLoadDuplicateGuard_Patch' not in raw:
        probs.append("class-level [HarmonyPatch] on MapLoadDuplicateGuard_Patch missing")
    body = _body(_code(src), r"IEnumerable<MethodBase>\s+TargetMethods\s*\(\s*\)")
    if body is None:
        return probs + ["TargetMethods missing"]
    want = ('AccessTools.Method(typeof(MapManager), "OnLevelFinishedLoading", '
            'new[] { typeof(Scene), typeof(LoadSceneMode) })')
    if want not in raw:
        probs.append("target is not OnLevelFinishedLoading(Scene, LoadSceneMode)")
    if not re.search(r"if\s*\(\s*target\s*==\s*null\s*\)\s*throw\s+new\s+Exception", body):
        probs.append("a missing target does not throw")
    if body.count("return") != 1 or "return new MethodBase[] { target };" not in _squash(body):
        probs.append("TargetMethods does not return exactly the one target")
    return probs


# The whole Prefix body, comments removed and string contents emptied. Read
# whole, not by fragments (round B LOW 1): a condition added anywhere, such as
# a constant false beside the handle compare, would make the skip reach every
# completion, and fragment checks pass it.
PREFIX_BODY = (
    "{ try { if (SpectatorPatchSupport.Suppress) return true; "
    "var cur = __instance.currentMap; if (cur == null) return true; "
    "if (!scene.IsValid()) return true; "
    "if (scene != cur.Scene) return true; "
    'Plugin.Log?.LogInfo("" + scene.name + ""); return false; '
    "} catch { return true; } }"
)


def check_prefix(src):
    """Spectators first, then a null current map, then a valid handle, then
    the handle compare; the one false return sits right under the compare and
    nowhere else; any exception runs vanilla. The body is compared whole."""
    probs = []
    code = _code(src)
    m = re.search(r"\[HarmonyPriority\(Priority\.First\)\]\s*private\s+static\s+bool\s+Prefix\s*"
                  r"\(\s*MapManager\s+__instance\s*,\s*Scene\s+scene\s*\)", code)
    if not m:
        return ["Prefix(MapManager __instance, Scene scene) at Priority.First missing"]
    body = _body(code, re.escape(code[m.start():m.end()]))
    flat = _squash(body)
    if flat != PREFIX_BODY:
        probs.append("the Prefix body is not exactly the guard: " + flat[:160])
    steps = [
        "try { if (SpectatorPatchSupport.Suppress) return true;",
        "var cur = __instance.currentMap; if (cur == null) return true;",
        "if (!scene.IsValid()) return true;",
        "if (scene != cur.Scene) return true;",
    ]
    at = 0
    for s in steps:
        k = flat.find(s, at)
        if k < 0:
            probs.append("step missing or out of order: " + s)
            return probs
        at = k + len(s)
    if flat.count("return false;") != 1:
        probs.append("Prefix must return false exactly once")
    elif flat.find("return false;") < at:
        probs.append("return false comes before the handle compare")
    if not flat.endswith("} catch { return true; } }"):
        probs.append("the catch does not fall back to vanilla (return true)")
    if flat.count("return true;") != 5:
        probs.append("Prefix has an extra or missing pass-through")
    return probs


def check_log(src):
    """One log line under the marker, naming the scene, right before the skip."""
    probs = []
    if src.count(MARKER) != 1:
        return ["marker %s occurs %d times in the guard" % (MARKER, src.count(MARKER))]
    flat = _squash(src)
    m = re.search(r'Plugin\.Log\?\.LogInfo\("\[MAPLOAD-DUP\] [^"]*" \+ scene\.name \+ "[^"]*"\); return false;', flat)
    if not m:
        probs.append("the skip does not log the marker and the scene name immediately before return false")
    return probs


CHECKS = {
    "target": ((GUARD,), check_target),
    "prefix": ((GUARD,), check_prefix),
    "log": ((GUARD,), check_log),
}

# Behaviour mutants: (check, file, old, new), the old text occurring once.
MUTANTS = [
    # M1: spectators no longer bypass
    ("prefix", GUARD, "                if (SpectatorPatchSupport.Suppress) return true;\n", ""),
    # M2: compare by name, which would skip a legitimate same-name reload
    ("prefix", GUARD, "if (scene != cur.Scene) return true;", "if (scene.name != cur.Scene.name) return true;"),
    # M3: skip without the compare
    ("prefix", GUARD, "                if (scene != cur.Scene) return true;\n", ""),
    # M4: no null check on the current map
    ("prefix", GUARD, "                if (cur == null) return true;\n", ""),
    # M5a: the log line dropped
    ("log", GUARD, "                Plugin.Log?.LogInfo(\"[MAPLOAD-DUP] skipped a second completion for scene '\" + scene.name\n"
                   "                    + \"'; the next loaded scene keeps its handler\");\n", ""),
    # M5b: the marker changed
    ("log", GUARD, "[MAPLOAD-DUP]", "[MAPLOAD]"),
    # M6a: wrong target name
    ("target", GUARD, '"OnLevelFinishedLoading",', '"OnLevelFinishedLoad",'),
    # M6b: a missing target no longer throws
    ("target", GUARD, "            if (target == null)\n                throw new Exception(\n"
                      "                    \"MapManager.OnLevelFinishedLoading(Scene, LoadSceneMode) not found - the map load duplicate guard has no target\");\n", ""),
    # M7: priority removed
    ("prefix", GUARD, "        [HarmonyPriority(Priority.First)]\n", ""),
    # M8: the catch returns false
    ("prefix", GUARD, "            catch { return true; }", "            catch { return false; }"),
    # M9: a constant false beside the compare, so every completion is skipped (round B LOW 1)
    ("prefix", GUARD, "if (scene != cur.Scene) return true;", "if (false && scene != cur.Scene) return true;"),
    # M10: a constant-false pass-through inserted right before the compare
    ("prefix", GUARD, "                if (scene != cur.Scene) return true;\n",
     "                if (cur == null && scene.IsValid()) return true;\n                if (scene != cur.Scene) return true;\n"),
    # M11: an invalid handle no longer passes through
    ("prefix", GUARD, "                if (!scene.IsValid()) return true;\n", ""),
    # M12: a throw after the compare sends every duplicate through the catch
    # to the base game's handler (the model trial's LOW on 108950fd)
    ("prefix", GUARD, "                if (scene != cur.Scene) return true;\n",
     "                if (scene != cur.Scene) return true;\n                if (scene == cur.Scene) throw new Exception();\n"),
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


def test_marker_is_unique_in_the_plugin():
    hits = [(p.name, _read(p).count(MARKER)) for p in sorted(PLUGIN.glob("*.cs"))]
    hits = [h for h in hits if h[1]]
    assert hits == [("MapLoadDuplicateGuard.cs", 1)], hits


def test_mutants_fail():
    assert {k for k, _, _, _ in MUTANTS} == set(CHECKS)
    for key, path, old, new in MUTANTS:
        assert path in CHECKS[key][0], "mutant %s edits a file its check does not read" % key
        src = _read(path)
        assert src.count(old) == 1, "mutant %s: its anchor occurs %d times: %r" % (key, src.count(old), old[:50])
        assert _run(key, (path, src.replace(old, new))) != [], "mutant %s survived its check: %r" % (key, old[:50])
