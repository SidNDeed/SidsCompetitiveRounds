"""A fault in an FFA pick phase does not stop the room. The driver runs in the harness
suite "guardedsteps"; these checks say that both places wait for the phase through it,
and that a fault ends the phase as its own end does."""
import pathlib

import pytest

from test_ffa_start_client import _body, _code, _need, _src

STOP = "if (pickUi != null) { try { gm.StopCoroutine(pickUi); } catch { } }"


def check_both_places(src):
    probs = _need(_body(src, "private static IEnumerator FfaTransition("), "yield return GuardedPickPhase(gm, winnerTeam);")
    probs += _need(_body(src, "public static IEnumerator FfaDoStartGame("), "yield return GuardedPickPhase(gm, -1);")
    if _code(src).count("FfaPickPhase(gm") != 1:
        probs.append("the phase is started somewhere without the guard")
    return probs


def check_guard(src):
    return _need(_body(src, "private static IEnumerator GuardedPickPhase("),
                 "return GuardedSteps.Run(FfaPickPhase(gm, roundWinnerTeam),",
                 "o => o is YieldInstruction || o is CustomYieldInstruction,", "EndPickPhase(gm);", "Plugin.Log.LogError(")


def check_one_end(src):
    end = _body(src, "private static void EndPickPhase(")
    phase = _body(src, "private static IEnumerator FfaPickPhase(")
    return (_need(end, "pickPhaseActive = false;", "pickDeadlineRealtime = 0f;", "pickDeadlineShared = false;", STOP,
                  "CleanupLocalPickUI();")
            + _need(phase, "pickUi = null; if (iPick) pickUi = gm.StartCoroutine(FfaLocalPickUI(", "EndPickPhase(gm);"))


CHECKS = {"both_places": check_both_places, "guard": check_guard, "one_end": check_one_end}

MUTANTS = [
    ("both_places", "yield return GuardedPickPhase(gm, winnerTeam);", "yield return FfaPickPhase(gm, winnerTeam);"),
    ("both_places", "yield return GuardedPickPhase(gm, -1);", "yield return FfaPickPhase(gm, -1);"),
    ("guard", "o is YieldInstruction || o is CustomYieldInstruction", "o is YieldInstruction"),
    ("guard", "                    EndPickPhase(gm);\n", ""),
    ("one_end", STOP, ""),
]


@pytest.mark.parametrize("name", sorted(CHECKS))
def test_holds(name):
    assert CHECKS[name](_src("FfaMode.cs")) == []


@pytest.mark.parametrize("name,old,new", MUTANTS)
def test_mutants_fail(name, old, new):
    src = _src("FfaMode.cs")
    assert src.count(old) == 1, "the mutation has nothing to change"
    assert CHECKS[name](src.replace(old, new)), "the check does not see it"


def test_the_harness_runs_the_suite():
    harness = pathlib.Path(__file__).resolve().parents[2] / "tools" / "client-rules-harness"
    assert _code((harness / "Main.cs").read_text(encoding="utf-8")).count('RunSuite("guardedsteps"') == 1
    proj = (harness / "client-rules-harness.csproj").read_text(encoding="utf-8")
    assert proj.count('Include="../../plugin/GuardedSteps.cs"') == 1
    assert proj.count('Include="GuardedStepsSelfTest.cs"') == 1
