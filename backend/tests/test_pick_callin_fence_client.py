"""Client source checks for bug 475 (lane fix475-1211).

Part A: the bug-329 publish (LocalPlayerIdPublishPatch) also writes the slot
into the local player's own property cache, after the publish, so vanilla's
whole-cache re-sends after the instantiate carry it.

Part B: PickCallInFence. Each check below names a state a pick passes through
and the place the fence must read it:
  * start: a StartPick prefix that refuses a fenced pick (so a DoPick that
    another patch held back is still fenced when it is first stepped);
  * deal: an outermost ReplaceCards postfix wrapper that checks the fence
    before every step;
  * selected: the pick sequence is tracked from StartPick to RPCA_DonePicking,
    and the call-in reads that state, not only IsPicking/pickrID;
  * cancel: nothing stops coroutines wholesale, and only this seat's own card
    entries are removed, never the list as a whole;
  * call-in: only the first call-in after a transition starts counts;
  * room: the fence state is reset at the reliable room exit;
  * extra pick: the 1v2 extra-pick grant is cleared wherever a pick is fenced.

Every check is a function from source text to a list of problems, and
test_mutants_fail applies one textual mutation per check and requires that
check to report a problem: a check that cannot fail is not a check.
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "plugin"
FENCE = PLUGIN / "PickCallInFence.cs"
FIXES = PLUGIN / "VanillaFixes.cs"
MAIN = PLUGIN / "Plugin.cs"


def _read(p):
    return p.read_text(encoding="utf-8-sig")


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
    """The brace-balanced body that follows the first match of header_rx."""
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


def _patch_body(src, target, method):
    """(class name, class body) of the class carrying [HarmonyPatch(typeof(target), "method")].
    Matched on the raw text, because _code empties the method-name string."""
    raw_rx = r'\[HarmonyPatch\(typeof\(' + target + r'\),\s*"' + method + r'"\)\]((?:\s*\[[^\]]*\])*)\s*internal static class\s+(\w+)'
    m = re.search(raw_rx, src)
    if not m:
        return None, None
    code = _code(src)
    return m.group(2), _body(code, r"class\s+" + m.group(2) + r"\b")


def check_start(src):
    probs = []
    name, body = _patch_body(src, "CardChoice", "StartPick")
    if body is None:
        return ["no StartPick patch in PickCallInFence.cs"]
    if "Priority.Last" not in body:
        probs.append("the StartPick prefix is not Priority.Last (the extra-pick grant must be written first)")
    if body.count("PickCallInFence.Fenced()") != 1:
        probs.append("the StartPick prefix does not read Fenced() exactly once")
    if "return false;" not in body:
        probs.append("the StartPick prefix never refuses the start")
    if "IsPicking = false" not in body:
        probs.append("a refused start does not leave IsPicking false")
    if "OnStartPick(" not in body:
        probs.append("an allowed start does not record the pick sequence")
    return probs


def check_deal(src):
    probs = []
    name, body = _patch_body(src, "CardChoice", "ReplaceCards")
    if body is None:
        return ["no ReplaceCards patch in PickCallInFence.cs"]
    if "[HarmonyPostfix]" not in body or "Postfix(" not in body:
        probs.append("the ReplaceCards patch is not a postfix")
    if "Priority.Last" not in body:
        probs.append("the deal wrapper is not Priority.Last (outermost)")
    if "GuardDeal(" not in body:
        probs.append("the deal is not wrapped by GuardDeal")
    g = _body(_code(src), r"IEnumerator\s+GuardDeal\s*\(")
    if g is None:
        probs.append("no GuardDeal")
    else:
        b = g.find("BlocksDeal(")
        mv = g.find(".MoveNext()")
        if b < 0 or mv < 0 or b > mv:
            probs.append("GuardDeal does not check BlocksDeal before stepping the inner deal")
        if "while" not in g:
            probs.append("GuardDeal checks only once, not before every step")
    return probs


def check_selected(src):
    probs = []
    code = _code(src)
    oc = _body(code, r"static void OnCallIn\s*\(")
    if oc is None or "_seqActive" not in oc:
        probs.append("OnCallIn does not read the pick-sequence state")
    er = _body(code, r"static void EndRunningPick\s*\(")
    if er is None or "_seqMine" not in er:
        probs.append("EndRunningPick decides ownership from pickrID alone")
    name, body = _patch_body(src, "CardChoice", "RPCA_DonePicking")
    if body is None or "OnDonePicking()" not in body:
        probs.append("the pick sequence is not closed at RPCA_DonePicking")
    return probs


def check_cancel(src):
    probs = []
    code = _code(src)
    if "StopAllCoroutines" in code:
        probs.append("PickCallInFence stops coroutines wholesale")
    er = _body(code, r"static void EndRunningPick\s*\(")
    if er is None:
        return probs + ["no EndRunningPick"]
    if re.search(r"\.Clear\s*\(", er):
        probs.append("EndRunningPick clears the whole card list")
    mine = er.find("!pv.IsMine) continue")
    rem = er.find(".RemoveAt(")
    if mine < 0 or rem < 0 or rem < mine:
        probs.append("EndRunningPick can remove a card entry another owner holds")
    return probs


def check_callin(src):
    probs = []
    oc = _body(_code(src), r"static void OnCallIn\s*\(")
    if oc is None:
        return ["no OnCallIn"]
    a = oc.find("if (!_awaitingCallIn) return;")
    s = oc.find("_callInEpoch = _epoch")
    if a < 0 or s < 0 or a > s:
        probs.append("a call-in is accepted without a transition awaiting one")
    if "_awaitingCallIn = false" not in oc:
        probs.append("a second call-in in one transition is accepted")
    nt = _body(_code(src), r"static void NewTransition\s*\(")
    if nt is None or "_awaitingCallIn = true" not in nt:
        probs.append("a new transition does not await its call-in")
    return probs


ROOM_PATHS = (
    ("OnLeftRoom", r"public void OnLeftRoom\s*\("),
    ("OnDisconnected", r"public void OnDisconnected\s*\("),
    ("OnJoinedRoom", r"public void OnJoinedRoom\s*\("),
)


def check_room(main_src):
    """The fence resets on each documented room edge: the reliable exit, a
    disconnect that may never reach OnLeftRoom, and every join (review r2)."""
    code = _code(main_src)
    probs = []
    for name, rx in ROOM_PATHS:
        body = _body(code, rx)
        if body is None:
            probs.append("no " + name)
            continue
        n = body.count("PickCallInFence.ResetForRoomChange()")
        if n != 1:
            probs.append("%s resets the pick fence %d times (want 1)" % (name, n))
    if "OnDisconnected" not in " ".join(probs):
        body = _body(code, r"public void OnDisconnected\s*\(")
        r = body.find("PickCallInFence.ResetForRoomChange()")
        e = body.find("if (Diag2v2.PendingSlot() < 0) return;")
        if e >= 0 and r > e:
            probs.append("OnDisconnected resets the pick fence after an early return")
    return probs


def check_extra(src):
    probs = []
    name, body = _patch_body(src, "CardChoice", "StartPick")
    if body is None or "ClearExtraPickGrant()" not in body:
        probs.append("a refused start leaves the 1v2 extra-pick grant set")
    er = _body(_code(src), r"static void EndRunningPick\s*\(")
    if er is None or "ClearExtraPickGrant()" not in er:
        probs.append("an ended pick leaves the 1v2 extra-pick grant set")
    return probs


def check_part_a(fixes_src):
    code = _code(fixes_src)
    body = _body(code, r"class\s+LocalPlayerIdPublishPatch\b")
    if body is None:
        return ["no LocalPlayerIdPublishPatch"]
    pub = body.find("local.SetCustomProperties(pre)")
    cache = body.find("var cache = local.CustomProperties")
    pid = body.find("cache[global::Player.VAR_PLAYERID] = slot")
    tid = body.find("cache[global::Player.VAR_TEAMID] = slot")
    probs = []
    if pub < 0:
        probs.append("the pre-spawn publish is gone")
    if cache < 0 or pid < 0 or tid < 0:
        probs.append("the local cache does not get both slot keys")
    elif pub >= 0 and min(cache, pid, tid) < pub:
        probs.append("the cache is written before the publish")
    return probs


CHECKS = {
    "start": (FENCE, check_start),
    "deal": (FENCE, check_deal),
    "selected": (FENCE, check_selected),
    "cancel": (FENCE, check_cancel),
    "callin": (FENCE, check_callin),
    "room_left": (MAIN, check_room),
    "room_disconnected": (MAIN, check_room),
    "room_joined": (MAIN, check_room),
    "extra": (FENCE, check_extra),
    "part_a": (FIXES, check_part_a),
}

# One mutation per check: (old, new) applied once to that check's file.
MUTANTS = {
    "start": ("if (!PickCallInFence.Fenced())", "if (true)"),
    "deal": ("if (BlocksDeal(createdEpoch)) yield break;", ""),
    "selected": ("if (!cc.IsPicking && !_seqActive) return;", "if (!cc.IsPicking) return;"),
    "cancel": ("ClearExtraPickGrant();\n            try { cc.pickrID = -1; } catch { }",
               "ClearExtraPickGrant();\n            cc.StopAllCoroutines();\n            try { cc.pickrID = -1; } catch { }"),
    "callin": ("if (!_awaitingCallIn) return;", ""),
    # One mutant per room edge (review r2): each anchor holds the comment line
    # above its call, so it names exactly one path.
    "room_left": ("// with the room, so a rejoin starts with no call-in awaited.\n"
                  "            try { PickCallInFence.ResetForRoomChange(); } catch { }", ""),
    "room_disconnected": ("// before the early return below, and idempotent.\n"
                          "            try { PickCallInFence.ResetForRoomChange(); } catch { }", ""),
    "room_joined": ("// anything this join starts can reach a call-in.\n"
                    "            try { PickCallInFence.ResetForRoomChange(); } catch { }", ""),
    "extra": ("                PickCallInFence.ClearExtraPickGrant();\n                __instance.pickrID = -1;",
              "                __instance.pickrID = -1;"),
    "part_a": ("cache[global::Player.VAR_TEAMID] = slot;", ""),
}


def _norm(s):
    return s.replace("\r\n", "\n")


def test_checks_pass_on_the_tree():
    for key, (path, fn) in CHECKS.items():
        probs = fn(_norm(_read(path)))
        assert probs == [], "%s: %s" % (key, probs)


def test_mutants_fail():
    assert set(MUTANTS) == set(CHECKS)
    for key, (old, new) in MUTANTS.items():
        path, fn = CHECKS[key]
        src = _norm(_read(path))
        assert src.count(old) == 1, "mutant %s: its anchor occurs %d times" % (key, src.count(old))
        mutated = src.replace(old, new)
        assert fn(mutated) != [], "mutant %s survived its check" % key


def test_no_doPick_skip_remains():
    # The round-1 build fenced only when DoPick was built; a held DoPick escaped.
    # The start check replaces it, so a DoPick skip here would be a second,
    # weaker fence that could disagree with the first.
    name, body = _patch_body(_norm(_read(FENCE)), "CardChoice", "DoPick")
    assert body is None
