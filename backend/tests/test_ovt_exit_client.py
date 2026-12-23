"""E-MEND2 4 (report 481): leaving a 1v2 room in the middle of a series frees the
own seat at once.

The room exit only forgot the series id, so the server held the seat until its
time limit. The decision is OvtExitRule.CauseAtExit, executed by the client rules
harness (suite "ovtexit"). What is checked here is where the client asks it: the
confirmed leave is noted before the room is left, and the exit tells the server
before the series id goes, because the leave names the series by that id. The two
who stay when the third one leaves a running game are told of as well: the leave
callback and the expiry of a held seat note it, and a landing ends the note.

Each check is a function from source text to a list of problems, and every
mutant must make it report one.
"""
import pathlib
import re

from test_client_rules_harness import _suites, harness_run  # noqa: F401  (the fixture that runs the harness)

ROOT = pathlib.Path(__file__).resolve().parents[2]
GSW = ROOT / "plugin" / "GameStateWatcher.cs"
ROW = ROOT / "plugin" / "EscLeaveRow.cs"
PLUG = ROOT / "plugin" / "Plugin.cs"
EXPIRY = ROOT / "plugin" / "TeamHoldExpiry.cs"
RULE = ROOT / "plugin" / "OvtExitRule.cs"

LOST = "bool ovtLost = TransportExit.TryGetFreshInvoluntary(TransportExit.NowSeconds(), out _);"
CAUSE = (LOST + " string ovtCause = OvtExitRule.CauseAtExit(photonRoomId, ApiClient.ActiveOvt1v2SeriesId,"
         " isTracking && !gameOverReported, ovtLost, ApiClient.ServerAcceptsInvoluntaryFfaCause);")
SEND = "if (ovtCause != null) { try { ApiClient.OvtLeaveQueue(ovtCause); } catch { } }"
FORGET = "ApiClient.ActiveOvt1v2SeriesId = null;"
NOTE = "try { OvtExitRule.NoteConfirmedLeave(PhotonNetwork.CurrentRoom?.Name); } catch { }"
LEAVE = "NetworkConnectionHandler.instance.NetworkRestart();"
LEFT = ("try { if (!held && !leaverIsSpectator) OvtExitRule.NoteOtherLeft("
        "PhotonNetwork.CurrentRoom?.Name, ApiClient.ActiveOvt1v2SeriesId); } catch { }")
EXPIRED = ("try { OvtExitRule.NoteOtherLeft("
           "Photon.Pun.PhotonNetwork.CurrentRoom?.Name, ApiClient.ActiveOvt1v2SeriesId); } catch { }")
JOINED = "OvtExitRule.NoteJoined();"
RULES = (
    "if (string.Equals(confirmed, roomName, StringComparison.Ordinal)) return TransportExit.InRoomExitTag;",
    "if (!gameRuns || connectionLost || !serverKnowsInvoluntary) return null;",
    "return string.Equals(otherLeft, roomName, StringComparison.Ordinal)"
    " && string.Equals(otherLeftSeries, heldSeriesId, StringComparison.Ordinal)"
    " ? TransportExit.InRoomInvoluntaryTag : null;",
)


def _read(p):
    return p.read_text(encoding="utf-8-sig").replace("\r\n", "\n")


def _squash(text):
    lines = [re.sub(r"(^|\s)//.*$", "", line) for line in text.split("\n")]
    return re.sub(r"\s+", " ", " ".join(lines))


def check_exit(src):
    flat = _squash(src)
    if flat.count(CAUSE) != 1 or flat.count(SEND) != 1 or flat.count(FORGET) != 1:
        return ["the 1v2 room exit does not ask and send exactly once"]
    probs = []
    branch = flat.rfind('if ((photonRoomId ?? "").StartsWith("ovt_")) {', 0, flat.index(CAUSE))
    if branch < 0 or not branch < flat.index(CAUSE) < flat.index(SEND) < flat.index(FORGET):
        probs.append("the leave is not told before the series id goes")
    elif flat.count("}", branch, flat.index(CAUSE)):
        probs.append("the question stands outside the 1v2 room's branch")
    return probs


def check_confirmed(src):
    flat = _squash(src)
    request = flat.index("internal static void Request(string context)")
    if flat.count(NOTE) != 1:
        return ["a confirmed leave is not noted"]
    if not request < flat.index(NOTE) < flat.index(LEAVE, request):
        return ["the leave is noted when the room is gone"]
    return []


def _in(flat, line, start, *order):
    """`line` stands once in the file, behind `start`, and the marks of `order`
    follow in that order, None for the line itself."""
    if flat.count(line) != 1 or start not in flat:
        return False
    at = flat.index(start)
    for mark in order:
        at = flat.find(line if mark is None else mark, at)
        if at < 0:
            return False
    return True


def check_other_left(src):
    flat = _squash(src)
    probs = []
    if not _in(flat, LEFT, "public void OnPlayerLeftRoom(Photon.Realtime.Player p)",
               "held = TeamHold.OnLeave(p, cut =>", "catch { held = false; }", None, "if (held || !diagActive) return;"):
        probs.append("another fighter's leave is not noted, or before it is known whether the seat is held")
    if not _in(flat, JOINED, "public void OnJoinedRoom()", None, "string joinedRoomName = null;"):
        probs.append("a landing does not end the note")
    return probs


def check_expiry(src):
    ok = _in(_squash(src), EXPIRED, "private static void VanillaLeave(TeamHoldRules.DropCut cut)",
             None, "TeamHold_VanillaLeaveStub.OnPlayerLeftRoom(nch, p);")
    return [] if ok else ["a held seat that did not come back is not noted before the room ends"]


def check_rule(src):
    flat = _squash(src)
    at = [flat.find(r) for r in RULES]
    return [] if -1 not in at and at == sorted(at) else ["a condition of the rule is missing or out of its order"]


def test_the_exit_tells_the_server_before_the_series_is_forgotten():
    src = _read(GSW)
    assert check_exit(src) == []
    send = "                    " + SEND + "\n"
    forget = "                    " + FORGET + "\n"
    assert src.count(send + forget) == 1
    for name, mutant in (
        ("nothing sent", src.replace(send, "")),
        ("sent after the id is gone", src.replace(send + forget, forget + send)),
        ("the untagged leave", src.replace("OvtLeaveQueue(ovtCause)", "OvtLeaveQueue()")),
        ("sent after a finished game", src.replace("isTracking && !gameOverReported, ovtLost", "isTracking, ovtLost")),
        ("sent before the first battle", src.replace("isTracking && !gameOverReported, ovtLost", "!gameOverReported, ovtLost")),
        ("a lost connection not looked at", src.replace("!gameOverReported, ovtLost,", "!gameOverReported, false,")),
        ("the server not asked", src.replace("ovtLost, ApiClient.ServerAcceptsInvoluntaryFfaCause)", "ovtLost, true)")),
    ):
        assert mutant != src and check_exit(mutant), name + " stayed green"
    assert check_exit(src.replace(send, "                    // control\n" + send)) == []


def test_only_the_players_own_leave_is_noted():
    src = _read(ROW)
    assert check_confirmed(src) == []
    line = "            " + NOTE + "\n"
    assert src.count(line) == 1
    assert check_confirmed(src.replace(line, "")), "no note stayed green"
    # nobody else notes one: an exit nobody confirmed must stay unknown
    others = [p.name for p in sorted((ROOT / "plugin").glob("*.cs"))
              if p.name not in ("EscLeaveRow.cs", "OvtExitRule.cs") and "NoteConfirmedLeave(" in _read(p)]
    assert others == []


def test_the_leave_of_another_fighter_is_noted_and_a_landing_ends_it():
    src = _read(PLUG)
    assert check_other_left(src) == []
    note = "            " + LEFT + "\n"
    gate = "            if (held || !diagActive) return;\n"
    joined = "            " + JOINED + "\n"
    assert src.count(note + gate) == 1 and src.count(joined) == 1
    for name, mutant in (
        ("no note", src.replace(note, "")),
        ("noted behind the gate of the 2v2 report", src.replace(note + gate, gate + note)),
        ("a held seat noted as gone", src.replace("if (!held && !leaverIsSpectator) OvtExit", "if (!leaverIsSpectator) OvtExit")),
        ("a spectator noted", src.replace("if (!held && !leaverIsSpectator) OvtExit", "if (!held) OvtExit")),
        ("a landing keeps the note", src.replace(joined, "")),
    ):
        assert mutant != src and check_other_left(mutant), name + " stayed green"
    assert check_other_left(src.replace(note, "            // control\n" + note)) == []

    src = _read(EXPIRY)
    assert check_expiry(src) == []
    note = "            " + EXPIRED + "\n"
    assert src.count(note) == 1
    assert check_expiry(src.replace(note, "")), "a hold that ran out without a note stayed green"


def test_every_condition_of_the_rule_stands():
    """The harness runs the rule; a fault planted in any one condition is red here
    and in its case there."""
    src = _read(RULE)
    assert check_rule(src) == []
    for name, old, new in (
        ("the confirmed leave", "if (string.Equals(confirmed, roomName, StringComparison.Ordinal)) return TransportExit.InRoomExitTag;", ""),
        ("no game runs", "!gameRuns || ", ""),
        ("the lost connection", "connectionLost || ", ""),
        ("the server", " || !serverKnowsInvoluntary)", ")"),
        ("the note's room", "string.Equals(otherLeft, roomName, StringComparison.Ordinal)", "true"),
        ("the note's series", "string.Equals(otherLeftSeries, heldSeriesId, StringComparison.Ordinal)", "true"),
        ("the cause", "? TransportExit.InRoomInvoluntaryTag", "? TransportExit.InRoomExitTag"),
    ):
        assert src.count(old) == 1 and check_rule(src.replace(old, new)), name + " stayed green"


def test_the_rule_runs_in_the_harness(harness_run):  # noqa: F811
    suites = _suites(harness_run)
    assert "ovtexit" in suites, "the OvtExitRule suite did not report"
    run, fail, verdict = suites["ovtexit"]
    assert (run, fail, verdict) == (26, 0, "PASS"), harness_run.stdout[-2000:]
