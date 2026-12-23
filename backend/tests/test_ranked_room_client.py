"""A room the server issued for a ranked game stays ranked.

A late, missing or "no" answer about the opponent's ranked setting made the game of
a ranked queue or a tournament a casual one. The rule is RankedRoomRules.ByKind,
executed by the client rules harness (suite "rankedroom"). Checked here: the join,
the opponent's answer, the game's start and the report ask it.
"""
import pathlib

import pytest

from _cs_structure import code_of
from test_client_rules_harness import _suites, harness_run  # noqa: F401  (the fixture that runs the harness)

ROOT = pathlib.Path(__file__).resolve().parents[2]
KIND = "private static bool RoomRankedByKind()"
POLL = "private static void PollRoomState()"
START = "private static void OnMatchStarted()"
OVER = "private static void OnGameOver(int winnerTeam)"
BY_SETTINGS = "Plugin.RankedEnabled.Value && opponentIsRanked && OpponentHasMod()"

# In each method these stand once, in this order.
WANTED = {
    KIND: ("string name = photonRoomId;", "if (room != null) { name = room.Name;",
           "return RankedRoomRules.ByKind(name, teamProperty, ffaEngine);"),
    POLL: ("bool isModIssued = RoomRankedByKind(); if (isModIssued) { matchIsRanked = true;",
           "if (inCrFf || RoomRankedByKind()) { matchIsRanked = true; } else { matchIsRanked = " + BY_SETTINGS + "; }"),
    START: ("bool isModIssued = RoomRankedByKind(); if (isModIssued) { matchIsRanked = true;",
            "bool rankedByKind = RoomRankedByKind();", "bool rankedBySettings = " + BY_SETTINGS + ";",
            "matchIsRanked = rankedByKind || rankedBySettings;"),
    OVER: ("if (!matchIsRanked && RoomRankedByKind()) {", "TryReportOvtMatch(", "TryReportTeamMatch(", "ApiClient.ReportMatch("),
}


def _src():
    return (ROOT / "plugin" / "GameStateWatcher.cs").read_text(encoding="utf-8-sig").replace("\r\n", "\n")


def _bodies(src):
    return {head: " ".join(code_of(src, head).split()) for head in WANTED}


def _broken(bodies):
    out = set()
    for head, parts in WANTED.items():
        at = [bodies[head].find(p) for p in parts]
        if -1 in at or at != sorted(at) or any(bodies[head].count(p) != 1 for p in parts):
            out.add(head)
    return out


@pytest.fixture(scope="module")
def bodies():
    return _bodies(_src())


def test_the_four_places_ask_the_rooms_kind(bodies):
    assert _broken(bodies) == set()


@pytest.mark.parametrize("head,old,new", [
    (KIND, "string name = photonRoomId;", 'string name = "";'),
    (POLL, "if (inCrFf || RoomRankedByKind())", "if (inCrFf)"),
    (START, "matchIsRanked = rankedByKind || rankedBySettings;", "matchIsRanked = rankedBySettings;"),
    (OVER, "if (!matchIsRanked && RoomRankedByKind()) {", "if (false) {"),
])
def test_each_planted_fault_is_seen(bodies, head, old, new):
    assert bodies[head].count(old) == 1, "the fault has nothing to change"
    assert _broken({**bodies, head: bodies[head].replace(old, new)}) == {head}


def test_the_rule_runs_in_the_harness(harness_run):  # noqa: F811
    suites = _suites(harness_run)
    assert "rankedroom" in suites, "the RankedRoomRules suite did not report"
    assert suites["rankedroom"] == (11, 0, "PASS"), harness_run.stdout[-2000:]
