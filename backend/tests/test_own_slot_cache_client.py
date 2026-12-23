"""Bug 475: a joiner's own slot stands in its own property cache.

The base game sends the whole cache again right after the player's body is made. A
seat that had hosted an earlier room still held team 0 there and sent it. Text
only: LocalPlayerIdPublishPatch writes both ids into the cache after it has
published them, and before the prefix ends (the base game's method runs then)."""
import pathlib

import pytest

from _cs_structure import code_of

FIXES = pathlib.Path(__file__).resolve().parents[2] / "plugin" / "VanillaFixes.cs"
PLAYER = "cache[global::Player.VAR_PLAYERID] = slot;"
TEAM = "cache[global::Player.VAR_TEAMID] = slot;"
PUBLISH = "local.SetCustomProperties(pre);"


def _patch():
    src = FIXES.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    return " ".join(code_of(src, "internal static class LocalPlayerIdPublishPatch").split())


def _holds(code):
    parts = ("private static void Prefix(PlayerAssigner __instance)", "int slot = PhotonNetwork.IsMasterClient ? 0 : 1;",
             PUBLISH, "var cache = local.CustomProperties; if (cache != null) { " + PLAYER + " " + TEAM + " }")
    at = [code.find(p) for p in parts]
    return -1 not in at and at == sorted(at)


def test_the_own_cache_carries_the_slot():
    assert _holds(_patch())


@pytest.mark.parametrize("old,new", [
    (TEAM, ""),
    (PLAYER, ""),
    ("var cache = local.CustomProperties;", "var cache = pre;"),
], ids=["the team is not written", "the player is not written", "another table is written"])
def test_each_planted_fault_is_seen(old, new):
    code = _patch()
    assert code.count(old) == 1, "the fault has nothing to change"
    assert not _holds(code.replace(old, new))
