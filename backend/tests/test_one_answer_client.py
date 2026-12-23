"""The check of a ranked opponent answers its caller once. The wrapper runs in the
harness suite "oneanswer"; this check says that the client's check hands out only the
wrapped callback, before anything can answer."""
import pytest

from test_client_rules_harness import _suites, harness_run  # noqa: F401  (the fixture that runs the harness)
from test_ffa_start_client import _body, _need, _src

HEAD = "public static void CheckOpponentRanked(string steamId, Action<bool> callback)"
WRAP = "callback = OneAnswer.Of(callback, ex => Plugin.Log.LogError("


def check_wrapped(src):
    body = _body(src, HEAD)
    probs = _need(body, WRAP, 'catch (Exception ex) { Plugin.Log.LogWarning("Opponent ranked check: the answer was not read: "')
    if WRAP in body and body.index(WRAP) > body.index("callback(false)"):
        probs.append("an answer is given before the callback is wrapped")
    return probs


MUTANTS = [
    ("callback = OneAnswer.Of(callback, ex =>", "Action<bool> once = OneAnswer.Of(callback, ex =>"),
    ('Plugin.Log.LogWarning("Opponent ranked check: the answer was not read: " + ex.GetType().Name);', ""),
]


def test_holds():
    assert check_wrapped(_src("ApiClient.cs")) == []


@pytest.mark.parametrize("old,new", MUTANTS)
def test_mutants_fail(old, new):
    src = _src("ApiClient.cs")
    assert src.count(old) == 1, "the mutation has nothing to change"
    assert check_wrapped(src.replace(old, new)), "the check does not see it"


def test_the_rule_runs_in_the_harness(harness_run):  # noqa: F811
    suites = _suites(harness_run)
    assert "oneanswer" in suites, "the OneAnswer suite did not report"
    assert suites["oneanswer"] == (7, 0, "PASS"), harness_run.stdout[-2000:]
