"""E-MEND2 1: a 2v2 series id that outlived its room must not take the next 1v1
game with it.

The id stays held after most 2v2 rooms. The next 1v1 game then read as a 2v2
one at its end: its report was refused ("BLOCKING 1v1 fallback in 2v2 context")
and the game was lost. The decision is HeldSeriesRule.TeamSeriesSpeaks, executed
by the client rules harness (suite "heldseries"). What is checked here is that
OnGameOver asks it, about the room this seat joined, before anything reads the
id, and that the ban of a real 2v2 room still stands behind it.

Each check is a function from source text to a list of problems, and every
mutant must make it report one.
"""
import pathlib
import re

from test_client_rules_harness import _suites, harness_run  # noqa: F401  (the fixture that runs the harness)

ROOT = pathlib.Path(__file__).resolve().parents[2]
GSW = ROOT / "plugin" / "GameStateWatcher.cs"

ASK = ("if (hasSeries && !HeldSeriesRule.TeamSeriesSpeaks(photonRoomId, roomIsCrFf, ApiClient.ActiveTeamSeriesId)) "
       "{ hasSeries = false;")


def _read(p):
    return p.read_text(encoding="utf-8-sig").replace("\r\n", "\n")


def _method(src, header, following):
    """The text from a method's header to the header of the next one, its line
    comments taken out and its white space squashed."""
    assert src.count(header) == 1, header
    a = src.index(header)
    b = src.index(following, a)
    lines = [re.sub(r"(^|\s)//.*$", "", line) for line in src[a:b].split("\n")]
    return re.sub(r"\s+", " ", " ".join(lines))


def check_game_over(src):
    body = _method(src, "private static void OnGameOver(int winnerTeam)", "ApiClient.ReportMatch(")
    probs = []
    if body.count(ASK) != 1:
        return ["a held id decides without the room's kind"]
    at = body.index(ASK)
    if body.count("hasSeries = ") != 2 or not body.index("bool hasSeries = ") < at:
        probs.append("the id is read again beside the rule's word")
    for reader in ("if (teamReportEligible && hasSeries)", "if (roomIsCrFf || hasSeries)", "BLOCKING 1v1 fallback"):
        if reader not in body:
            probs.append("gone: " + reader)
        elif body.index(reader) < at:
            probs.append("asked before the rule: " + reader)
    return probs


ANY_ID = ("                    hasSeries = false;\n", "")
OPEN_ROOM = ("TeamSeriesSpeaks(photonRoomId,", "TeamSeriesSpeaks(PhotonNetwork.CurrentRoom?.Name,")
NO_BAN = ("if (roomIsCrFf || hasSeries)", "if (hasSeries)")


def test_a_1v1_game_is_reported_beside_a_held_2v2_series():
    src = _read(GSW)
    assert check_game_over(src) == []
    for old, new in (ANY_ID, OPEN_ROOM, NO_BAN):
        assert src.count(old) == 1, old
        assert check_game_over(src.replace(old, new)), "stayed green: %r" % (new or old)
    # control: a comment changes nothing
    assert check_game_over(src.replace("            bool routedTeamMatch = false;\n",
                                       "            // control\n            bool routedTeamMatch = false;\n", 1)) == []


LAST = "if (shouldReport && HeldSeriesRule.NamesAnotherMode(photonRoomId)) { shouldReport = false;"


def check_last_gate(src):
    """Behind both routes (each ends in a catch that goes on) and before the send."""
    body = _method(src, "private static void OnGameOver(int winnerTeam)", "ApiClient.ReportMatch(")
    if body.count(LAST) != 1:
        return ["a game of another mode's room can be sent as a 1v1 one"]
    at = body.index(LAST)
    probs = []
    for route in ("[1v2] routing error", "[POLL] 2v2 routing error"):
        if body.count(route) != 1 or body.index(route) > at:
            probs.append("a route ends behind the gate: " + route)
    if body.count("if (shouldReport) {") != 1 or body.index("if (shouldReport) {") < at:
        probs.append("the send does not stand behind the gate")
    if body.count("shouldReport = ") != 2:
        probs.append("the word is changed again")
    return probs


def test_no_game_of_another_modes_room_is_sent_as_a_1v1_result():
    src = _read(GSW)
    assert check_last_gate(src) == []
    gate = "if (shouldReport && HeldSeriesRule.NamesAnotherMode(photonRoomId))"
    for old, new in (
        (gate, "if (false)"),
        (gate, gate.replace("photonRoomId", "PhotonNetwork.CurrentRoom?.Name")),
        ("                shouldReport = false;\n", ""),
        ("            if (shouldReport)\n", "            if (!isOfflineMatch && electedReporter)\n"),
    ):
        assert src.count(old) == 1, old
        assert check_last_gate(src.replace(old, new)), "stayed green: %r" % (new or old)


def test_the_rule_runs_in_the_harness(harness_run):  # noqa: F811
    suites = _suites(harness_run)
    assert "heldseries" in suites, "the HeldSeriesRule suite did not report"
    run, fail, verdict = suites["heldseries"]
    assert (run, fail, verdict) == (58, 0, "PASS"), harness_run.stdout[-2000:]
