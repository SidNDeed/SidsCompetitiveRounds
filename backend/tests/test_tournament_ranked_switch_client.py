"""Ranked is switched on for a tournament match with the F5 menu closed too.

NativeUI._EnsureRankedEnabledForTournamentMatch does it, once per match. Only
the menu's own refresh called it, so a player who never opened the menu played
the match with Ranked off. The loop that runs every 20 seconds with the menu
closed (ApiClient.TournamentHeartbeatLoop) calls it now for every active match,
and a fault in it cannot end that loop, which also keeps the player marked as
ready.

Text only, on the two members' own code. Each planted fault turns the one rule
it breaks red."""

import os

from _cs_structure import code_of

PLUGIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "plugin")
EACH = "foreach (var m in CachedMyActiveTournamentMatches)"
CALL = "try { NativeUI._EnsureRankedEnabledForTournamentMatch(m); } catch { }"
SKIP = "if (string.IsNullOrEmpty(m.tournament_id) || seen.Contains(m.tournament_id)) continue;"
CONSENT = " || !Plugin.DataConsentGranted) return;"
SEEN = "if (_autoEnabledRankedForMatches.Contains(m.match_id)) return;"
NOTE = "_autoEnabledRankedForMatches.Add(m.match_id);"


def _members():
    out = {}
    for key, name, signature in (
            ("loop", "ApiClient.cs", "private static IEnumerator TournamentHeartbeatLoop()"),
            ("switch", "NativeUI.cs", "internal static void _EnsureRankedEnabledForTournamentMatch("
                                      "ApiClient.ActiveTournamentMatch m)")):
        with open(os.path.join(PLUGIN, name), encoding="utf-8-sig") as fh:
            out[key] = code_of(fh.read(), signature)
    return out


def _in_order(code, *parts):
    at = -1
    for part in parts:
        at = code.find(part, at + 1)
        if at < 0:
            return False
    return True


def _broken(members):
    rules = {
        # ahead of the line that skips a second match of one tournament
        "every match": _in_order(members["loop"], EACH, CALL, SKIP),
        "consent first": _in_order(members["switch"], CONSENT, NOTE, "Plugin.RankedEnabled.Value = true;",
                                   "ApiClient.ToggleRanked(sid, true);"),
        "once per match": _in_order(members["switch"], SEEN, NOTE),
    }
    return {name for name, holds in rules.items() if not holds}


PLANTS = (
    ("the loop does not call it", "loop", ((CALL, ""),), "every match"),
    ("a fault in it ends the loop", "loop", ((CALL, "NativeUI._EnsureRankedEnabledForTournamentMatch(m);"),),
     "every match"),
    ("a second match of one tournament is left out", "loop", ((CALL, ""), (SKIP, SKIP + " " + CALL)), "every match"),
    ("consent is not asked", "switch", ((CONSENT, ") return;"),), "consent first"),
    ("it fires at every tick", "switch", ((SEEN, ""),), "once per match"),
)


def test_ranked_goes_on_for_every_active_tournament_match_with_the_menu_closed():
    members = _members()
    assert _broken(members) == set()
    for label, key, changes, rule in PLANTS:
        code = members[key]
        for old, new in changes:
            assert code.count(old) == 1, (label, old, code.count(old))
            code = code.replace(old, new)
        assert _broken({**members, key: code}) == {rule}, (label, _broken({**members, key: code}))
