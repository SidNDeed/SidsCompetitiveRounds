"""An open tournament match does not make another game a rated one.

NativeUI._EnsureRankedEnabledForTournamentMatch switches Ranked on for a player whose
tournament match is open. The F5 menu's refresh calls it, and nothing else does.

The loop that runs every 20 seconds with the menu closed (ApiClient.
TournamentHeartbeatLoop) must not: the server rates the games of an open bracket match
by itself, whatever the two Ranked settings say, so the loop has nothing to add. What
it did instead, and what `test_the_loop_never_switches` holds off, is three cases:
  * in a casual game against somebody else Ranked went on, and that game was rated;
  * an async match, open for days, switched Ranked on far from any game of that match;
  * a player who had turned Ranked off found it on again after every start of the game,
    because the list of matches dealt with is kept in memory only.

In the menu the switch does nothing in a room with anybody but this match's opponent,
and leaves no note then, so that the next refresh asks again. When Ranked is on already,
the match is noted first: turned off by hand later, Ranked stays off in this run.

Text only, on the members' own code. Each planted fault turns the one rule it breaks
red."""

import os

import pytest

from _cs_structure import code_of

PLUGIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "plugin")
NAME = "_EnsureRankedEnabledForTournamentMatch"
SIGNATURES = {
    "loop": ("ApiClient.cs", "private static IEnumerator TournamentHeartbeatLoop()"),
    "menu": ("NativeUI.cs", "private static void RefreshTournamentGameIndicator()"),
    "switch": ("NativeUI.cs", "static void " + NAME + "(ApiClient.ActiveTournamentMatch m)"),
}
EACH = "foreach (var m in CachedMyActiveTournamentMatches) { "
MENU = "foreach (var m in activeMatches) " + NAME + "(m);"
CONSENT = " || !Plugin.DataConsentGranted) return;"
SEEN = "if (_autoEnabledRankedForMatches.Contains(m.match_id)) return; "
NOTE = "_autoEnabledRankedForMatches.Add(m.match_id);"
ON = "if (Plugin.RankedEnabled != null && Plugin.RankedEnabled.Value) { " + NOTE + " return; } "
ROOM = "bool inRoom = GameStateWatcher.IsInRoom || Photon.Pun.PhotonNetwork.InRoom; "
WHO = "var others = RoomActors.OtherActiveFighters(); "
GUARD = ("if (inRoom && (others.Length != 1 || string.IsNullOrEmpty(m.opponent_steam_id) "
         "|| RoomActors.SteamIdOf(others[0]) != m.opponent_steam_id)) return; ")
WRITE = "Plugin.RankedEnabled.Value = true;"
TELL = "ApiClient.ToggleRanked(sid, true);"


def _text(name):
    with open(os.path.join(PLUGIN, name), encoding="utf-8-sig") as fh:
        return fh.read()


@pytest.fixture(scope="module")
def members():
    return {key: " ".join(code_of(_text(name), signature).split())
            for key, (name, signature) in SIGNATURES.items()}


def _in_order(code, *parts):
    at = -1
    for part in parts:
        at = code.find(part, at + 1)
        if at < 0:
            return False
    return True


def _broken(members):
    loop, menu, switch = members["loop"], members["menu"], members["switch"]
    guard, on = switch.find(GUARD), switch.find(ON)
    # the notes for a switch, without the one for "on already"
    rest = switch.replace(ON, " " * len(ON))
    note = rest.find(NOTE)
    # whatever the step reads or writes stands behind the question of consent
    deeds = [switch.find(p) for p in ("_autoEnabledRankedForMatches", "Plugin.RankedEnabled", "ToggleRanked", "InRoom")]
    rules = {
        "the loop never switches": not any(w in loop for w in (NAME, "RankedEnabled", "ToggleRanked")),
        "the menu asks": menu.count(MENU) == 1,
        "consent first": CONSENT in switch and switch.find(CONSENT) < min(d for d in deeds if d >= 0),
        "once per match": rest.count(NOTE) == 1 and _in_order(rest, SEEN, NOTE, WRITE, TELL),
        "on already is noted first": on >= 0 and (guard < 0 or on < guard),
        "both room sources": switch.count(ROOM) == 1,
        "not with somebody else": guard >= 0 and _in_order(switch, WHO, GUARD, WRITE),
        "a refused look leaves no note": guard < 0 or note < 0 or guard < note,
    }
    return {name for name, holds in rules.items() if not holds}


def _planted(members, key, changes):
    code = members[key]
    for old, new in changes:
        assert code.count(old) == 1, ("the fault has nothing to change", old, code.count(old))
        code = code.replace(old, new)
    return _broken({**members, key: code})


def test_the_loop_never_switches(members):
    assert "the loop never switches" not in _broken(members)
    assert NAME not in _text("ApiClient.cs"), "ApiClient.cs names the switch"
    call = "try { NativeUI." + NAME + "(m); } catch { } "
    assert _planted(members, "loop", ((EACH, EACH + call),)) == {"the loop never switches"}


def test_the_menu_switches_only_away_from_other_games(members):
    assert _broken(members) == set()


@pytest.mark.parametrize("key,changes,rule", [
    ("menu", ((MENU, ""),), "the menu asks"),
    ("switch", ((CONSENT, ") return;"),), "consent first"),
    ("switch", ((SEEN, ""),), "once per match"),
    ("switch", ((GUARD + NOTE, GUARD),), "once per match"),
    ("switch", ((ON, ""),), "on already is noted first"),
    ("switch", ((ON, ON.replace(NOTE + " ", "")),), "on already is noted first"),
    ("switch", ((ON, ""), (GUARD, GUARD + ON)), "on already is noted first"),
    ("switch", ((ROOM, ROOM.replace(" || Photon.Pun.PhotonNetwork.InRoom", "")),), "both room sources"),
    ("switch", ((ROOM, ROOM.replace("GameStateWatcher.IsInRoom || ", "")),), "both room sources"),
    ("switch", ((GUARD, ""),), "not with somebody else"),
    ("switch", ((GUARD, GUARD.replace("others.Length != 1 || ", "")),), "not with somebody else"),
    ("switch", ((GUARD, GUARD.replace("string.IsNullOrEmpty(m.opponent_steam_id) || ", "")),), "not with somebody else"),
    ("switch", ((GUARD + NOTE, NOTE + " " + GUARD),), "a refused look leaves no note"),
], ids=["menu_call_gone", "consent_not_asked", "every_refresh", "no_note", "on_already_not_asked",
        "on_already_no_note", "on_already_behind_the_guard", "photon_left_out", "watcher_left_out",
        "guard_gone", "anybody_beside_the_opponent", "empty_id_counts", "guard_behind_the_note"])
def test_each_planted_fault_is_seen(members, key, changes, rule):
    assert _planted(members, key, changes) == {rule}
