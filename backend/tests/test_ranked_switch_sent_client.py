"""The Ranked switch is sent until the server has answered.

A press that the server did not answer was lost, and the repeat after a refused
session carried the setting of the press. The order of a repeat (wait, ask, read the
setting, send) runs in the harness suite "rankedrepeat". The text checks say that
ApiClient.RetryToggleRanked is that repeat with the live press, account, consent and
setting, that a newer press makes the older one void, and that a refusal that is an
answer is not repeated."""
import pytest

from test_client_rules_harness import _suites, harness_run  # noqa: F401  (the fixture that runs the harness)
from test_ffa_start_client import _body, _need, _src

SEND = "public static void ToggleRanked("
REPEAT = "private static IEnumerator RetryToggleRanked(string steamId, int attempt, int press, float wait)"
FITS = "() => RankedRepeat.Fits(press, _rankedPress, steamId, MatchTracker.LocalSteamId, Plugin.DataConsentGranted),"
SETTING = "() => Plugin.RankedEnabled.Value,"
AFTER = ("{ return RankedRepeat.After(wait > 0f ? new WaitForSecondsRealtime(wait) : (object)WaitForRankedSession(), "
         + FITS + " " + SETTING + " setting => ToggleRanked(steamId, setting, attempt, press: press)); }")
VOID = "if (press != _rankedPress) return;"
SLOW = "float wait = attempt == 1 ? 5f : attempt == 2 ? 15f : attempt == 3 ? 45f : 60f;"
NOT_TAKEN = 'if (status == 401 || status >= 500 || (status == 0 && response != "no-consent" && response != "outdated"))'


def _problems(src):
    probs = _need(_body(src, SEND), "if (attempt == 1) press = ++_rankedPress;", VOID + " long status =",
                  "else if (status == 401 && attempt < 3)", "RetryToggleRanked(steamId, attempt + 1, press, 0f)",
                  NOT_TAKEN + " { " + SLOW, "RetryToggleRanked(steamId, attempt + 1, press, wait)")
    if _body(src, REPEAT) != AFTER:
        probs.append("the repeat is not the one that the harness runs")
    return probs


def test_the_switch_is_sent_until_it_is_answered():
    assert _problems(_src("ApiClient.cs")) == []


@pytest.mark.parametrize("old,new", [
    (VOID, ""),
    (FITS, "() => true,"),
    (SETTING, "() => true,"),
    (SLOW, "float wait = 5f;"),
    ('response != "no-consent" && ', ""),
], ids=["an older press speaks", "the repeat asks nothing", "the setting is carried over", "no slower pace",
        "a refusal without consent is repeated"])
def test_each_planted_fault_is_seen(old, new):
    src = _src("ApiClient.cs")
    assert src.count(old) == 1, "the fault has nothing to change"
    assert _problems(src.replace(old, new))


def test_a_repeat_runs_in_the_harness(harness_run):  # noqa: F811
    suites = _suites(harness_run)
    assert "rankedrepeat" in suites, "the RankedRepeat suite did not report"
    assert suites["rankedrepeat"] == (6, 0, "PASS"), harness_run.stdout[-2000:]
