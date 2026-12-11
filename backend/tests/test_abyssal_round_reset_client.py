"""Client source checks for bug 466 (lane fix466-1211): Abyssal Countdown's
form is reset at the accepted point or round end, before the pick, when every
fighter runs the fix; one verdict per transition, decided by the master.

Each check is a function from source text to a list of problems, and
test_mutants_fail applies one textual mutation per check and requires that
check to report a problem.
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "plugin"
ABY = PLUGIN / "AbyssalRoundReset.cs"
MAIN = PLUGIN / "Plugin.cs"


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


def check_edge(src):
    code = _code(src)
    cls = _body(code, r"class\s+AbyssalRoundResetPatch\b")
    if cls is None:
        return ["no AbyssalRoundResetPatch"]
    probs = []
    if "__state = __instance != null && !__instance.isTransitioning;" not in cls:
        probs.append("the prefix does not record the false-to-true edge")
    if "if (!__state || __instance == null || !__instance.isTransitioning) return;" not in cls:
        probs.append("the postfix acts on a transition it did not see start")
    if "OnTransition(" not in cls:
        probs.append("the postfix does not hand the transition to OnTransition")
    return probs


def check_master_decides(src):
    body = _body(_code(src), r"static void OnTransition\s*\(")
    if body is None:
        return ["no OnTransition"]
    probs = []
    m = body.find("if (PhotonNetwork.IsMasterClient)")
    if m < 0:
        return ["no master branch"]
    master = body[m:]
    if "ShouldApply()" not in master or "SetCustomProperties(" not in master:
        probs.append("the master does not judge and publish the verdict")
    if body[:m].count("ShouldApply()") != 1:   # the offline arm only
        probs.append("a non-master online machine judges the quorum itself")
    tail = body[body.rfind("return;"):]   # after the master branch: the non-master arm
    if "TryApplyFromRoom(" not in tail or "ShouldApply()" in tail:
        probs.append("a non-master machine does not follow the published verdict")
    return probs


def check_follow(src):
    body = _body(_code(src), r"static void TryApplyFromRoom\s*\(")
    if body is None:
        return ["no TryApplyFromRoom"]
    probs = []
    if "if (_pendingKey == null) return;" not in body:
        probs.append("a verdict applies with no pending transition")
    if "if (parts[0] != master.ActorNumber.ToString(CultureInfo.InvariantCulture)) return;" not in body:
        probs.append("a verdict is accepted from someone other than the current master")
    if "if (parts[1] != _pendingKey) return;" not in body:
        probs.append("a verdict for another transition is accepted")
    if "Plugin.modDisabled || !PatchesLive || !_staged" not in body:
        probs.append("a machine that does not advertise the fix follows the verdict")
    return probs


def check_window(src):
    code = _code(src)
    probs = []
    cls = _body(code, r"class\s+AbyssalRoundResetCallInPatch\b")
    if cls is None or "EndPending()" not in cls:
        probs.append("the call-in does not close the verdict window")
    if not re.search(r'\[HarmonyPatch\(typeof\(MapManager\), "RPCA_CallInNewMapAndMovePlayers"\)\]\s*internal static class AbyssalRoundResetCallInPatch', src):
        probs.append("the window-closing patch is not on the call-in RPC")
    ap = _body(code, r"static void Apply\s*\(")
    if ap is None or ap.find("_pendingKey = null;") < 0 or ap.find("_pendingKey = null;") > ap.find("ResetAll()"):
        probs.append("a transition can be reset more than once")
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


def check_wiring(main_src):
    body = _body(_code(main_src), r"public void OnRoomPropertiesUpdate\s*\(")
    if body is None:
        return ["no OnRoomPropertiesUpdate"]
    return [] if body.count("AbyssalRoundReset.OnRoomProps(") == 1 else ["the verdict is not read on arrival"]


CHECKS = {
    "edge": (ABY, check_edge),
    "master_decides": (ABY, check_master_decides),
    "follow": (ABY, check_follow),
    "window": (ABY, check_window),
    "quorum": (ABY, check_quorum),
    "wiring": (MAIN, check_wiring),
}

MUTANTS = {
    "edge": ("if (!__state || __instance == null || !__instance.isTransitioning) return;",
             "if (__instance == null) return;"),
    "master_decides": ("            TryApplyFromRoom(\"own transition\");\n",
                       "            if (ShouldApply()) Apply(\"own judgement\");\n"),
    "follow": ("if (parts[0] != master.ActorNumber.ToString(CultureInfo.InvariantCulture)) return;", ""),
    "window": ("            try { AbyssalRoundReset.EndPending(); } catch { }\n", ""),
    "quorum": ("if (fighterCount == 0) return false;", "if (fighterCount == 0) return true;"),
    "wiring": ("            try { AbyssalRoundReset.OnRoomProps(propertiesThatChanged); } catch { }\n", ""),
}


def test_checks_pass_on_the_tree():
    for key, (path, fn) in CHECKS.items():
        probs = fn(_read(path))
        assert probs == [], "%s: %s" % (key, probs)


def test_mutants_fail():
    assert set(MUTANTS) == set(CHECKS)
    for key, (old, new) in MUTANTS.items():
        path, fn = CHECKS[key]
        src = _read(path)
        assert src.count(old) == 1, "mutant %s: its anchor occurs %d times" % (key, src.count(old))
        assert fn(src.replace(old, new)) != [], "mutant %s survived its check" % key
