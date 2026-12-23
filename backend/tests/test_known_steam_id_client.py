"""A known Steam id is never replaced by Photon's name for the player.

Which source wins is executed by the harness suite "steamid"
(tools/client-rules-harness/SteamIdRulesSelfTest.cs). Here: that IdentifyLocalPlayer
asks it, before Steam's answer is taken and before Photon's is."""
import pathlib

import pytest

from _cs_structure import code_of
from test_client_rules_harness import _suites, harness_run  # noqa: F401  (the fixture that runs the harness)

GSW = pathlib.Path(__file__).resolve().parents[2] / "plugin" / "GameStateWatcher.cs"
SIG = "private static void IdentifyLocalPlayer()"
TAKE = "if (SteamIdRules.Pick(localSteamId, steamId.m_SteamID) == SteamIdRules.Source.Steam)"
KEEP = "if (SteamIdRules.Pick(localSteamId, 0) == SteamIdRules.Source.Known)"
LINE = 'Plugin.Log?.LogInfo("[POLL] Steam gave no id just now; the known one stays.");'


def _method():
    src = GSW.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    return " ".join(code_of(src, SIG).split())


def _problems(body):
    parts = ("SteamUser.GetSteamID();", TAKE, "localSteamId = steamId.m_SteamID.ToString();", KEEP,
             "localSteamId = PhotonNetwork.LocalPlayer?.UserId")
    at = [body.find(p) for p in parts]
    if -1 in at or at != sorted(at):
        return ["the rule is not asked in its place: %r" % list(zip(parts, at))]
    kept = body[at[3]:at[4]]
    kept = kept[:kept.index("}")]
    probs = []
    if "localSteamId =" in kept or "localDisplayName =" in kept:
        probs.append("a kept id or name is written")
    if kept.count("return;") != 1 or kept.count(LINE) != 1:
        probs.append("a kept id does not end the method with one line in the log")
    return probs


def test_a_known_steam_id_stays():
    assert _problems(_method()) == []


@pytest.mark.parametrize("old,new", [
    (KEEP, "if (false)"),
    (TAKE, "if (steamId.m_SteamID != 0)"),
    (LINE, LINE + ' localDisplayName = CleanPlayerName(PhotonNetwork.LocalPlayer?.NickName ?? "Unknown");'),
], ids=["Photon's name wins", "any number of Steam's wins", "the name is replaced"])
def test_each_planted_fault_is_seen(old, new):
    body = _method()
    assert body.count(old) == 1, "the fault has nothing to change"
    assert _problems(body.replace(old, new))


def test_the_rule_runs_in_the_harness(harness_run):  # noqa: F811
    suites = _suites(harness_run)
    assert "steamid" in suites, "the SteamIdRules suite did not report"
    assert suites["steamid"] == (8, 0, "PASS"), harness_run.stdout[-2000:]
