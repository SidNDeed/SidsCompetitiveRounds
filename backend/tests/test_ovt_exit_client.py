"""E-MEND2 4 (report 481): leaving a 1v2 room in the middle of a series frees the
own seat at once.

The room exit only forgot the series id, so the server held the seat until its
time limit. The decision is OvtExitRule.CauseAtExit, executed by the client rules
harness (suite "ovtexit"). What is checked here is where the client asks it: the
confirmed leave is noted before the room is left, and the exit tells the server
before the series id goes, because the leave names the series by that id.

Each check is a function from source text to a list of problems, and every
mutant must make it report one.
"""
import pathlib
import re

from test_client_rules_harness import _suites, harness_run  # noqa: F401  (the fixture that runs the harness)

ROOT = pathlib.Path(__file__).resolve().parents[2]
GSW = ROOT / "plugin" / "GameStateWatcher.cs"
ROW = ROOT / "plugin" / "EscLeaveRow.cs"

CAUSE = "string ovtCause = OvtExitRule.CauseAtExit(photonRoomId, ApiClient.ActiveOvt1v2SeriesId);"
SEND = "if (ovtCause != null) { try { ApiClient.OvtLeaveQueue(ovtCause); } catch { } }"
FORGET = "ApiClient.ActiveOvt1v2SeriesId = null;"
NOTE = "try { OvtExitRule.NoteConfirmedLeave(PhotonNetwork.CurrentRoom?.Name); } catch { }"
LEAVE = "NetworkConnectionHandler.instance.NetworkRestart();"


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


def test_the_rule_runs_in_the_harness(harness_run):  # noqa: F811
    suites = _suites(harness_run)
    assert "ovtexit" in suites, "the OvtExitRule suite did not report"
    run, fail, verdict = suites["ovtexit"]
    assert (run, fail, verdict) == (13, 0, "PASS"), harness_run.stdout[-2000:]
