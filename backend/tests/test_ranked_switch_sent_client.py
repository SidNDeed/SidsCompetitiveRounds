"""The Ranked switch is sent until the server has answered.

A press that the server did not answer was lost, and the repeat after a refused
session carried the setting of the press. Text only, on ApiClient.ToggleRanked and
RetryToggleRanked: a newer press makes the older one void; the repeat waits first,
asks press, account and consent again, and reads the setting then; a refusal that
is an answer is not repeated."""
import pytest

from test_ffa_start_client import _body, _need, _src

SEND = "public static void ToggleRanked("
REPEAT = "private static IEnumerator RetryToggleRanked(string steamId, int attempt, int press, float wait)"
WAIT = "if (wait > 0f) yield return new WaitForSecondsRealtime(wait);"
ASK = "if (press != _rankedPress || steamId != MatchTracker.LocalSteamId || !Plugin.DataConsentGranted) yield break;"
AGAIN = "ToggleRanked(steamId, Plugin.RankedEnabled.Value, attempt, press: press);"
VOID = "if (press != _rankedPress) return;"
SLOW = "float wait = attempt == 1 ? 5f : attempt == 2 ? 15f : attempt == 3 ? 45f : 60f;"
NOT_TAKEN = 'if (status == 401 || status >= 500 || (status == 0 && response != "no-consent" && response != "outdated"))'


def _problems(src):
    send, repeat = _body(src, SEND), _body(src, REPEAT)
    probs = _need(send, "if (attempt == 1) press = ++_rankedPress;", VOID + " long status =",
                  "else if (status == 401 && attempt < 3)", "RetryToggleRanked(steamId, attempt + 1, press, 0f)",
                  NOT_TAKEN + " { " + SLOW, "RetryToggleRanked(steamId, attempt + 1, press, wait)")
    at = [repeat.find(p) for p in (WAIT, ASK, AGAIN)]
    if -1 in at or at != sorted(at) or not repeat.endswith(AGAIN + " }") or repeat.rfind("yield return") > at[1]:
        probs.append("the repeat does not wait, then ask, then read the setting")
    return probs


def test_the_switch_is_sent_until_it_is_answered():
    assert _problems(_src("ApiClient.cs")) == []


@pytest.mark.parametrize("old,new", [
    (VOID, ""),
    (ASK, ""),
    ("ToggleRanked(steamId, Plugin.RankedEnabled.Value, attempt, press: press);",
     "ToggleRanked(steamId, true, attempt, press: press);"),
    (SLOW, "float wait = 5f;"),
    ('response != "no-consent" && ', ""),
], ids=["an older press speaks", "the repeat asks nothing", "the setting is carried over", "no slower pace",
        "a refusal without consent is repeated"])
def test_each_planted_fault_is_seen(old, new):
    src = _src("ApiClient.cs")
    assert src.count(old) == 1, "the fault has nothing to change"
    assert _problems(src.replace(old, new))
