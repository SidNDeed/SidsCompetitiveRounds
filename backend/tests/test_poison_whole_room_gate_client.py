"""Client source checks for bug 472 (lane fix472-1211).

The damage-over-time protocol replaced vanilla for a modded victim even when
another fighter in the room did not run the mod: CapableVictim read only the
victim owner's capability. The fix gates CapableVictim, the one input that
scheduling, echo acceptance and the ghost fallback read, on a whole-room
decision (RoomAllCapable), latched at game start and at every point boundary
and reset at room exit.

Each check is a function from source text to a list of problems, and
test_mutants_fail applies one textual mutation per check and requires that
check to report a problem.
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


def check_gate(src):
    body = _body(_code(src), r"static bool CapableVictim\s*\(")
    if body is None:
        return ["no CapableVictim"]
    probs = []
    if body.count("RoomAllCapable()") != 1:
        probs.append("CapableVictim does not read RoomAllCapable exactly once")
    g = body.find("if (!RoomAllCapable()) return false;")
    c = body.find("_capCache.TryGetValue")
    if g < 0 or c < 0 or g > c:
        probs.append("the whole-room gate does not refuse before the per-owner cache answers")
    return probs


def check_judge(src):
    body = _body(_code(src), r"static bool JudgeAllCapable\s*\(")
    if body is None:
        return ["no JudgeAllCapable"]
    probs = []
    if "RawNonSpectators()" not in body:
        probs.append("the judgement does not read the replicated non-spectator list")
    if "CapabilityProp" not in body:
        probs.append("the judgement does not read the capability property")
    if "list.Count == 0) { detail = \"\"; return false; }" not in body:
        probs.append("an empty fighter list does not fail closed")
    if not re.search(r"if \(!ok\) all = false;", body):
        probs.append("one incapable fighter does not close the gate")
    return probs


def check_latch(src):
    code = _code(src)
    probs = []
    nb = _body(code, r"static void NotePointBoundary\s*\(")
    if nb is None or nb.count("LatchAllCapable(") != 1:
        probs.append("the point boundary does not latch the gate exactly once")
    m = re.search(r'\[HarmonyPatch\(typeof\(GM_ArmsRace\), "DoStartGame"\)\]\s*internal static class (\w+)', src)
    if not m:
        probs.append("no DoStartGame patch latches the gate")
    else:
        b = _body(code, r"class\s+" + m.group(1) + r"\b")
        if b is None or "LatchAllCapable(" not in b or "HarmonyPrefix" not in b:
            probs.append("the DoStartGame patch is not a prefix that latches the gate")
    rb = _body(code, r"static bool RoomAllCapable\s*\(")
    if rb is None or "if (!ffa && _allCapLatch != AllCapLive) return _allCapLatch == 1;" not in rb:
        probs.append("RoomAllCapable does not answer from the latch once latched")
    return probs


def check_reset(src):
    code = _code(src)
    # The room-exit reset that clears the per-owner capability cache.
    m = re.search(r"private static void ResetForRoomExit\s*\(", code)
    body = _body(code, r"private static void ResetForRoomExit\s*\(") if m else None
    if body is None:
        return ["no private ResetForRoomExit"]
    return [] if body.count("ResetAllCapable()") == 1 else ["the room exit does not reset the gate"]


def check_readers(src):
    # Every protocol branch reads the decision through CapableVictim; a reader
    # that read the owner's property directly would bypass the gate.
    code = _code(src)
    probs = []
    if code.count("CapableVictim(") != 3:   # the definition, the echo path, the scheduler
        probs.append("PoisonSync has %d CapableVictim( sites (want 3)" % code.count("CapableVictim("))
    fixes = _code(_read(PLUGIN / "VanillaFixes.cs"))
    if fixes.count("PoisonSync.CapableVictim(") != 1:
        probs.append("the ghost fallback no longer reads CapableVictim")
    return probs


CHECKS = {
    "gate": check_gate,
    "judge": check_judge,
    "latch": check_latch,
    "reset": check_reset,
    "readers": check_readers,
}

MUTANTS = {
    "gate": ("                if (!RoomAllCapable()) return false;\n", ""),
    "judge": ('if (list == null || list.Count == 0) { detail = "no fighters"; return false; }',
              'if (list == null || list.Count == 0) { detail = "no fighters"; return true; }'),
    "latch": ('            LatchAllCapable("point-boundary");   // bug 472: the decision for the next point\n', ""),
    "reset": ("                ResetAllCapable();   // bug 472: the next room is judged afresh\n", ""),
    "readers": ("if (!CapableVictim(view)) return;", "if (false) return;"),
}


def test_checks_pass_on_the_tree():
    src = _read(SYNC)
    for key, fn in CHECKS.items():
        assert fn(src) == [], "%s: %s" % (key, fn(src))


def test_mutants_fail():
    assert set(MUTANTS) == set(CHECKS)
    src = _read(SYNC)
    for key, (old, new) in MUTANTS.items():
        assert src.count(old) == 1, "mutant %s: its anchor occurs %d times" % (key, src.count(old))
        assert CHECKS[key](src.replace(old, new)) != [], "mutant %s survived its check" % key
