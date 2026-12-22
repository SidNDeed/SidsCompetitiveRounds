"""Every pre-join capability is staged in the fence before a join, and none of
them writes a line a frame while it is refused in a room.

The fault: PoisonSync was staged by the tick alone, so an online room joined
before a tick could stage was played without it, and every stager wrote an
error every frame while a room lasted. The rule of the lines runs in
the harness suite "stagerefusals"; these checks say that the game's code uses it
and that the fence and the stagers are the same set. Each check goes from the
sources to a list of problems; test_mutants_fail requires the named check to
report one for every mutation, and test_controls_pass that it reports none for a
change that is no fault.
"""
import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "plugin"
DECL = "static void StageCapability(string"
VF, PS, RA, GSW, PL = ("VanillaFixes.cs", "PoisonSync.cs", "RoomActors.cs", "GameStateWatcher.cs", "Plugin.cs")


def _read(p):
    return p.read_text(encoding="utf-8-sig").replace("\r\n", "\n")


_CACHE = {}


def _sources():
    """The files these checks read: every stager's file, the fence, the two with
    the poll. A new file with a stager is found here by itself."""
    if not _CACHE:
        for p in PLUGIN.glob("*.cs"):
            text = _read(p)
            if DECL in text or p.name in (VF, GSW, PL):
                _CACHE[p.name] = text
    return dict(_CACHE)


def _ws(text):
    return " ".join(text.split())


def _close(masked, i):
    """The offset after the brace that closes the one at i."""
    depth = 0
    for j in range(i, len(masked)):
        depth += {"{": 1, "}": -1}.get(masked[j], 0)
        if depth == 0:
            return j + 1
    raise AssertionError("no closing brace")


TOKEN = re.compile(r'//[^\n]*|/\*.*?\*/|(?:\$@|@\$|@)"(?:[^"]|"")*"|\$?"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])+\'', re.S)


def _blank(text):
    return re.sub(r"[^\n]", " ", text)


def _member(src, signature):
    """One member's body twice, at the same offsets: without its comments, and
    without its literals as well."""
    assert src.count(signature) == 1, (signature, src.count(signature))
    chunk = src[src.index(signature):]
    masked = TOKEN.sub(lambda m: _blank(m.group(0)), chunk[:40000])
    code = TOKEN.sub(lambda m: _blank(m.group(0)) if m.group(0)[0] == "/" else m.group(0), chunk[:40000])
    i = masked.index("{")
    end = _close(masked, i)
    return code[i:end], masked[i:end]


def _next(src, at):
    """How far it is from here to the next class of the file, or to its end."""
    m = re.compile(r"^    (?:internal|public) .*\bclass \w+", re.M).search(src, at)
    return (m.start() if m else len(src)) - at


def _stagers(srcs):
    """{class: (class text from its declaration, stage body)} by the declaration."""
    out = {}
    for name, src in srcs.items():
        for m in re.finditer(re.escape(DECL), src):
            line = src[src.rfind("\n", 0, m.start()) + 1:m.start()]
            if "//" in line:
                continue
            owner = [c for c in re.finditer(r"^    (?:internal|public) static (?:partial )?class (\w+)", src, re.M)
                     if c.start() < m.start()][-1]
            assert owner.group(1) not in out, "two stagers in " + owner.group(1)
            out[owner.group(1)] = (src[owner.start():m.start()], _member(src[m.start():owner.end() + _next(src, owner.end())], DECL)[0])
    return out


CALL = re.compile(r'(\w+)\.StageCapability\("pre-join"\)')


def check_the_fence_stages_every_stager(srcs):
    body, _ = _member(srcs[VF], "private static void BeforeJoin(")
    called = CALL.findall(body)
    have = sorted(_stagers(srcs))
    return ([] if sorted(called) == have else ["the fence stages %s, the plugin has %s" % (sorted(called), have)])


def check_each_call_has_its_own_try(srcs):
    body, masked = _member(srcs[VF], "private static void BeforeJoin(")
    bad = []
    for c in CALL.finditer(body):
        opens = [m.end() - 1 for m in re.finditer(r"\btry\s*\{", masked)
                 if m.end() <= c.start() < _close(masked, m.end() - 1)]
        if not opens:
            bad.append(c.group(1) + " has no try")
            continue
        at = masked.rindex("try", 0, opens[-1])
        if masked[:at].count("{") - masked[:at].count("}") != 1 or masked[:at].rstrip()[-1] not in "{};":
            bad.append(c.group(1) + " is called under a condition")
        end = _close(masked, opens[-1])
        if _ws(body[opens[-1] + 1:c.start()]):
            bad.append(c.group(1) + " is not the first statement of its try")
        if not re.match(r"\s*catch \(Exception ex\) \{ VanillaFixSupport\.LogError\(", body[end:]):
            bad.append(c.group(1) + ": its catch says nothing")
    if re.search(r"\b(return|throw)\b", masked):
        bad.append("the fence can end before its last call")
    return bad


REFUSED = ("if (PhotonNetwork.InRoom) { string refused = _refusals.InRoom(PhotonNetwork.CurrentRoom?.Name); "
           "if (refused != null) Plugin.Log.LogWarning(refused); return; } "
           "string left = _refusals.Left(); if (left != null) Plugin.Log.LogInfo(left);")


def check_each_stager_uses_the_shared_refusal(srcs):
    bad = []
    for cls, (head, stage) in sorted(_stagers(srcs).items()):
        flat = _ws(stage)
        if flat.count(REFUSED) != 1 or flat.count("PhotonNetwork.InRoom") != 1:
            bad.append(cls + " does not refuse by the shared rule")
        m = re.findall(r'private static readonly StageRefusals _refusals\s*=\s*new StageRefusals\("(\[[^"]+\])",\s*"[^"]+"\);',
                       head)
        if len(m) != 1 or '"%s staged ' % m[0] not in stage:
            bad.append(cls + " has no refusal of its own under its own tag")
        write = flat.find("SetCustomProperties(")
        if not 0 <= flat.find(REFUSED) < write:
            bad.append(cls + " writes before the refusal")
    return bad


def check_a_disabled_seat_stages_nothing(srcs):
    """The fence is asked on a seat that another mod has switched off, too."""
    bad = []
    for cls, (_, stage) in sorted(_stagers(srcs).items()):
        flat = _ws(stage)
        m = re.search(r"if \(Plugin\.modDisabled\) \{ _stageFailedPermanently = true; return; \}", flat)
        if not m or m.start() > flat.index("SetCustomProperties("):
            bad.append(cls + " stages on a disabled seat")
    return bad


def check_a_repeated_fault_has_a_clock(srcs):
    """The faults of the poll repeat 10 times a second or each frame."""
    gsw, plug, vf = srcs[GSW], srcs[PL], srcs[VF]
    ach = _ws(_member(gsw, "private static void SafeAchLog(")[0])
    token = _ws(_member(gsw, "private static void TickTeamToken(")[0])
    clock = _ws(_member(vf, "internal static bool SaidLately(")[0])
    want = [
        (ach, "if (VanillaFixSupport.SaidLately(message)) return; Plugin.Log.LogInfo("),
        (token, 'if (!VanillaFixSupport.SaidLately("TickTeamToken")) Plugin.Log.LogWarning('),
        (_ws(plug), 'if (!VanillaFixSupport.SaidLately("GameStateWatcher.Poll")) Plugin.Log.LogError($"Poll error: '),
        (clock, "if (LastErrors.TryGetValue(name, out last) && now - last < 5f) return true; LastErrors[name] = now; return false;"),
    ]
    return ["missing: " + w for text, w in want if text.count(w) != 1]


CHECKS = (check_the_fence_stages_every_stager, check_each_call_has_its_own_try,
          check_each_stager_uses_the_shared_refusal, check_a_disabled_seat_stages_nothing,
          check_a_repeated_fault_has_a_clock)

POISON_CALL = ('            try { PoisonSync.StageCapability("pre-join"); }\n'
               '            catch (Exception ex) { VanillaFixSupport.LogError("GrowPreJoinSync(poison)", ex); }\n')
DISABLED = "                if (Plugin.modDisabled) { _stageFailedPermanently = true; return; }\n"
NEW_STAGER = ("    internal static class Tenth\n    {\n        internal static void StageCapability(string source)\n"
              "        {\n        }\n    }\n\n")

# (check, file, old, new)
MUTANTS = {
    "poison-out-of-the-fence": (check_the_fence_stages_every_stager, VF, POISON_CALL, ""),
    "a-new-stager-not-in-the-fence": (check_the_fence_stages_every_stager, VF,
                                      "    [HarmonyPatch]\n    internal static class GrowPreJoinSyncPatch\n",
                                      NEW_STAGER + "    [HarmonyPatch]\n    internal static class GrowPreJoinSyncPatch\n"),
    "two-in-one-try": (check_each_call_has_its_own_try, VF,
                       'try { WeaponCooldownReset.StageCapability("pre-join"); }',
                       'try { FfaMode.StageJoinNumbering(null, false, ""); WeaponCooldownReset.StageCapability("pre-join"); }'),
    "a-return-in-the-fence": (check_each_call_has_its_own_try, VF, POISON_CALL,
                              "            if (PhotonNetwork.OfflineMode) return;\n" + POISON_CALL),
    "a-call-under-a-condition": (check_each_call_has_its_own_try, VF, POISON_CALL,
                                 "            if (!PhotonNetwork.OfflineMode)\n" + POISON_CALL),
    "a-line-of-its-own": (check_each_stager_uses_the_shared_refusal, RA,
                          "                    if (refused != null) Plugin.Log.LogWarning(refused);\n",
                          '                    Plugin.Log.LogError("[2v2-DC] refusing to stage while in a room");\n'),
    "the-count-never-said": (check_each_stager_uses_the_shared_refusal, PS,
                             "                if (left != null) Plugin.Log.LogInfo(left);\n", ""),
    "another-stagers-tag": (check_each_stager_uses_the_shared_refusal, RA,
                            'new StageRefusals("[2v2-DC]"', 'new StageRefusals("[SAW-CAP]"'),
    "disabled-seat-stages-poison": (check_a_disabled_seat_stages_nothing, PS, DISABLED, ""),
    "poll-error-each-frame": (check_a_repeated_fault_has_a_clock, PL,
                              'if (!VanillaFixSupport.SaidLately("GameStateWatcher.Poll")) ', ""),
    "ach-fault-each-poll": (check_a_repeated_fault_has_a_clock, GSW,
                            "if (VanillaFixSupport.SaidLately(message)) return; ", ""),
}

CONTROLS = {
    "a-comment-in-the-fence": (VF, POISON_CALL, "            // here\n" + POISON_CALL),
    "other-words": (RA, "the newer rule for who reports", "the new rule for who reports"),
}


def _changed(srcs, name, old, new):
    assert srcs[name].count(old) == 1, (name, old[:70], srcs[name].count(old))
    return dict(srcs, **{name: srcs[name].replace(old, new)})


@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
def test_checks_hold(check):
    assert check(_sources()) == []


@pytest.mark.parametrize("which", sorted(MUTANTS))
def test_mutants_fail(which):
    check, name, old, new = MUTANTS[which]
    assert check(_changed(_sources(), name, old, new)), "the check does not see it"


@pytest.mark.parametrize("which", sorted(CONTROLS))
def test_controls_pass(which):
    srcs = _changed(_sources(), *CONTROLS[which])
    assert [p for check in CHECKS for p in check(srcs)] == []


def test_the_stagers_are_found():
    """The set is read from the declarations; an empty reading would pass."""
    assert {"PoisonSync", "GrowNormalize", "SawTargetSync", "DcReportSync", "WeaponCooldownReset"} <= set(_stagers(_sources()))


def test_the_harness_runs_the_suite():
    main = _read(ROOT / "tools" / "client-rules-harness" / "Main.cs")
    proj = _read(ROOT / "tools" / "client-rules-harness" / "client-rules-harness.csproj")
    assert main.count('RunSuite("stagerefusals"') == 1
    assert proj.count('Include="../../plugin/StageRefusals.cs"') == 1
    assert proj.count('Include="StageRefusalsSelfTest.cs"') == 1
