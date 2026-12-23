"""HOST-AFTER-SANDBOX: after the Sandbox (or any offline room) the game's own Host Room and
Quick Match asked for a room before a connection stood, and our notice told the code of a room
that did not exist. What the client's sources must say:

* the game's flag isConnectedToMaster is put back, from the facts CreateRoom itself asks for,
  before every wait of the game; the queue joiner still puts it back on its own as well;
* the code of a hosted room is copied and told only when its room is entered; a room that is
  refused, or does not come within the bound, is told and ends in the menu, but not while the
  player goes back, to a match or to watch one.

Each claim runs on the tree, on mutations that must red and on a control edit that must stay
green. The rules are executed by the client rules harness (suite
"hostroom"), at the end here.
"""
import functools
import re
from pathlib import Path

import pytest

from _cs_structure import CsParseError, mask_code, strip_comments_only
from test_client_rules_harness import _suites, harness_run  # noqa: F401  (the fixture that runs the harness)

PL, VF, HR = "Plugin.cs", "VanillaFixes.cs", "HostRoom.cs"
JOINER = "public class QueueRoomJoiner : MonoBehaviour"
CALLBACKS = "public class Cr2v2DiagCallbacks : MonoBehaviour,"
START = "private void StartNCHConnect()"
SETTLE = "internal static void Settle(NetworkConnectionHandler nch, string who)"
PATCH = "internal static class ConnectFlagBeforeWaitPatch"
HOST = "internal static class HostRoom"
WATCH = "private static IEnumerator Watch(NetworkConnectionHandler nch, string code)"
LEAVING = "private static bool Leaving(NetworkConnectionHandler nch)"
CREATE_FAILED = "internal static void CreateFailed(short returnCode)"
FAILED = "private static void Failed(string why)"
CODE = "internal static class HostRoomCodeClipboardPatch"


PLUGIN = Path(__file__).resolve().parents[2] / "plugin"
_masked = functools.lru_cache(maxsize=None)(mask_code)
_code = functools.lru_cache(maxsize=None)(strip_comments_only)


@functools.lru_cache(maxsize=1)
def _read_all():
    return tuple((p.name, p.read_text(encoding="utf-8")) for p in sorted(PLUGIN.glob("*.cs")))


def _tree():
    return dict(_read_all())


def _one(text, sig):
    """The single brace-balanced block after `sig`, found over the masked text."""
    masked = _masked(text)
    assert masked.count(sig) == 1, "%d blocks match %r" % (masked.count(sig), sig)
    a = masked.find("{", masked.index(sig) + len(sig))
    depth = 0
    for i in range(a, len(masked)):
        depth += {"{": 1, "}": -1}.get(masked[i], 0)
        if depth == 0:
            return a, i + 1
    raise CsParseError("unbalanced braces after %r" % sig)


def _span(text, sig, within=None):
    if within is None:
        return _one(text, sig)
    a, b = _one(text, within)
    c, d = _one(text[a:b], sig)
    return a + c, a + d


def _body(text, sig, within=None):
    a, b = _span(text, sig, within)
    return _code(text[a:b])


def _replace_within(src, fname, sig, old, new, within=None):
    """The anchor stands once in the block after `sig`, and is replaced there."""
    t = src[fname]
    a, b = _span(t, sig, within)
    assert t[a:b].count(old) == 1, "edit anchor %r occurs %d times inside %r in %s" % (old, t[a:b].count(old), sig, fname)
    return {**src, fname: t[:a] + t[a:b].replace(old, new, 1) + t[b:]}


def _control_comment(fname, sig):
    def edit(src):
        a, _ = _span(src[fname], sig)
        return {**src, fname: src[fname][:a + 1] + "\n            // control\n" + src[fname][a + 1:]}
    return edit


def _flat(text):
    return re.sub(r"\s+", " ", text)


def _order(text, why, *parts):
    """Each part stands in `text`, one behind the other; `why` is what a red says."""
    at = -1
    for part in parts:
        n = text.find(part, at + 1)
        assert n >= 0, "%s [%s]" % (why, part)
        at = n


def _reds(claim, mutations, control):
    """`claim` holds on the tree and after `control`, and each mutation (name, edit, piece of
    the message) reds it with that message (a parse failure is not a red)."""
    src = _tree()
    claim(src)
    for name, mutate, why in mutations:
        m = mutate(src)
        assert m != src, "%s changed nothing" % name
        try:
            claim(m)
        except CsParseError as e:
            raise AssertionError("%s broke parsing instead of the claim: %s" % (name, e))
        except AssertionError as e:
            assert why in str(e), "%s went red for another reason: %s" % (name, e)
            continue
        raise AssertionError("%s STAYED GREEN" % name)
    c = control(src)
    assert c != src, "the control changed nothing"
    claim(c)


def _in(fname, sig, old, new, within=None):
    return lambda s: _replace_within(s, fname, sig, old, new, within=within)


# ---------------------------------------------------------------- the flag

def _claim_flag(src):
    writes = sorted((f, _code(t).count("isConnectedToMaster = ")) for f, t in src.items()
                    if "isConnectedToMaster = " in t and "isConnectedToMaster = " in _code(t))
    assert writes == [(HR, 1), (PL, 1)], "the flag is written by the helper and by the queue joiner: %s" % writes
    b = _flat(_body(src[HR], SETTLE))
    _order(b, "the flag is not judged by what CreateRoom asks for", "bool offline = PhotonNetwork.OfflineMode;",
           "ConnectFlagRules.Holds(offline, PhotonNetwork.Server == Photon.Realtime.ServerConnection.MasterServer, "
           "PhotonNetwork.IsConnectedAndReady)) return;", "nch.isConnectedToMaster = false;")
    assert '[HarmonyPatch(typeof(NetworkConnectionHandler), "WaitForConnect")]' in _code(src[HR]), "the game's own wait is not met"
    p = _flat(_body(src[HR], PATCH))
    assert "[HarmonyPrefix] private static void BeforeWait(NetworkConnectionHandler __instance) { ConnectFlag.Settle(__instance, " in p, \
        "the game's own wait starts with a flag nobody looked at"
    st = _flat(_body(src[PL], START, within=JOINER))
    _order(st, "the queue joiner waits with a flag nobody looked at", "PhotonNetwork.Disconnect();",
           "nch.isConnectedToMaster = false;", "[QUEUE-JOINER] connect flag reset (was=", "nch.StartCoroutine(nch.DoActionWhenConnected(")


def test_the_flag_is_put_back_before_every_wait():
    _reds(_claim_flag, [
        ("the joiner without it", _in(PL, START, "nch.isConnectedToMaster = false;", "", within=JOINER),
         "by the helper and by the queue joiner: [('HostRoom.cs', 1)]"),
        ("the game's wait without it", _in(HR, PATCH, 'ConnectFlag.Settle(__instance, "[HOSTROOM]");', ""),
         "the game's own wait starts with a flag nobody looked at"),
        ("offline mode not asked", _in(HR, SETTLE, "ConnectFlagRules.Holds(offline,", "ConnectFlagRules.Holds(false,"),
         "the flag is not judged by what CreateRoom asks for [ConnectFlagRules.Holds(offline,"),
        ("never put back", _in(HR, SETTLE, "                nch.isConnectedToMaster = false;\n", ""),
         "by the helper and by the queue joiner: [('Plugin.cs', 1)]"),
    ], _control_comment(HR, SETTLE))


# ---------------------------------------------------------------- the code

def _claim_code(src):
    hook = _flat(_body(src[VF], CODE))
    assert "HostRoom.Shown(roomCode);" in hook, "nobody waits for the room of a code"
    assert "ShowNotification" not in hook and "systemCopyBuffer" not in hook, "the code is told when the game draws it"
    host = _flat(_body(src[HR], HOST))
    assert host.count("systemCopyBuffer = ") == 1 and host.count(" Announce(") == 2, "the code is told in more than one place"
    assert "if (Wait.Entered(room, PhotonNetwork.OfflineMode)) Announce(room);" in host, "a code is told for any room"
    joined = _flat(_body(src[PL], "public void OnJoinedRoom()", within=CALLBACKS))
    assert joined.count("try { HostRoom.Joined(); } catch { }") == 1, "nobody says that the room stands"
    refused = _flat(_body(src[PL], "public void OnCreateRoomFailed(short returnCode, string message)", within=CALLBACKS))
    _order(refused, "a refused room is only heard in a 2v2", "HostRoom.CreateFailed(returnCode);", "return;")
    refusal = _flat(_body(src[HR], CREATE_FAILED))
    assert "if (Wait.Drop(" in refusal, "a refusal without a waiting code is told"
    assert "if (Wait.Drop(Leaving(NetworkConnectionHandler.instance))) Failed(" in refusal, "a refusal does not ask who is leaving"
    assert host.count(" Failed(") == 3, "a failure is told from another place"
    watch = _flat(_body(src[HR], WATCH))
    leaving = _flat(_body(src[HR], LEAVING))
    assert leaving.count("return ") == 1 and "return nch == null || " in leaving, "who is leaving is not one question"
    assert "|| nch.m_restarting ||" in leaving, "a player who went back is told of a failure"
    assert "!string.IsNullOrEmpty(Plugin.PendingRankedRoom)" in leaving, "the way to a match is broken off"
    assert "SpectatorSession.IsLocalSpectator" in leaving, "the way to a game to watch is broken off"
    assert "if (Wait.Over(Time.realtimeSinceStartup, Leaving(nch))) Failed(" in watch, "the wait does not ask who is leaving"
    _order(_flat(_body(src[HR], FAILED)), "the player is left in the waiting picture",
           "CompetitiveUI.ShowNotification(", "NetworkConnectionHandler.instance.NetworkRestart();")


def test_a_code_is_told_only_when_its_room_stands_and_a_missing_room_ends_in_the_menu():
    _reds(_claim_code, [
        ("told when it is drawn", _in(VF, CODE, "HostRoom.Shown(roomCode);", "HostRoom.Shown(roomCode); GUIUtility.systemCopyBuffer = roomCode;"),
         "the code is told when the game draws it"),
        ("told for any room", _in(HR, HOST, "if (Wait.Entered(room, PhotonNetwork.OfflineMode)) Announce(room);", "Announce(room);"),
         "a code is told for any room"),
        ("the entry not heard", _in(PL, "public void OnJoinedRoom()", "try { HostRoom.Joined(); } catch { }", "", within=CALLBACKS),
         "nobody says that the room stands"),
        ("the refusal not heard", _in(PL, "public void OnCreateRoomFailed(short returnCode, string message)",
                                      "try { HostRoom.CreateFailed(returnCode); } catch { }", "", within=CALLBACKS),
         "a refused room is only heard in a 2v2 [HostRoom.CreateFailed"),
        ("the refusal does not ask", _in(HR, CREATE_FAILED, "Leaving(NetworkConnectionHandler.instance)", "false"),
         "a refusal does not ask who is leaving"),
        ("a player who went back is told of a failure", _in(HR, LEAVING, "nch.m_restarting || ", ""),
         "a player who went back is told of a failure"),
        ("a match that comes meanwhile", _in(HR, LEAVING, " || !string.IsNullOrEmpty(Plugin.PendingRankedRoom)", ""),
         "the way to a match is broken off"),
        ("a game to watch that comes meanwhile", _in(HR, LEAVING, "\n                   || SpectatorSession.IsLocalSpectator", ""),
         "the way to a game to watch is broken off"),
        ("the rule not told who is leaving", _in(HR, WATCH, "Time.realtimeSinceStartup, Leaving(nch)", "Time.realtimeSinceStartup, false"),
         "the wait does not ask who is leaving"),
        ("left in the waiting picture", _in(HR, FAILED, "            NetworkConnectionHandler.instance.NetworkRestart();\n", ""),
         "the player is left in the waiting picture [NetworkConnectionHandler"),
    ], _control_comment(HR, FAILED))


# ---------------------------------------------------------------- the rules, executed

@pytest.mark.parametrize("line", [
    "flag: on the master server it holds got=True",
    "flag: in offline mode it does not got=False",
    "host: before: offline room left got=asked on the name server",
    "host: offline room left got=room",
    "host: back online by the menu got=room",
    "host: already on the master server got=room",
    "code: told when its room is entered got=True, waits False",
    "code: another room tells nothing got=False, waits False",
    "code: no room, over at 20 s and once got=at 20s, 1 time",
    "code: a player on the way to a match ends it without a word got=False, waits False, False",
    "code: refused, then nothing is left to be over got=True,False,False",
    "code: refused on the way to a match ends it without a word got=False,False,False",
])
def test_the_rules_in_every_case(harness_run, line):  # noqa: F811
    assert "[hostroom] PASS " + line + "\n" in harness_run.stdout.replace("\r\n", "\n"), line


def test_the_hostroom_suite_ran_every_case_and_none_failed(harness_run):  # noqa: F811
    suites = _suites(harness_run)
    assert "hostroom" in suites, "the hostroom suite did not report"
    run, fail, verdict = suites["hostroom"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[hostroom\] (PASS|FAIL) ", harness_run.stdout, re.M))
    # 4 flags, 9 ways to host, 10 codes; raise it when cases are added
    assert printed == run and run >= 23, (printed, run)
