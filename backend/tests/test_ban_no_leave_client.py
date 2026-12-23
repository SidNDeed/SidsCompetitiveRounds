"""A scheduled tournament's match is not left because the opponent is banned.

Text only, on ApiClient.CheckOpponentRanked: in a room `sct-...` that carries the
tournament mark the check answers "no" and returns before the leave and its notice.
Every other room, an async match in a room by code included, is left as before."""
import pytest

from test_ffa_start_client import _body, _src

HEAD = "public static void CheckOpponentRanked(string steamId, Action<bool> callback)"
STAY = ('if (data.banned) { if (GameStateWatcher.IsTournamentMatch '
        '&& (Photon.Pun.PhotonNetwork.CurrentRoom?.Name ?? "").StartsWith("sct-", StringComparison.Ordinal)) {')
END = "callback(false); return; }"
NOTICE = '"Your opponent is banned from the mod - leaving match."'
LEAVE = "Photon.Pun.PhotonNetwork.LeaveRoom();"


def _problems(body):
    if body.count(STAY) != 1:
        return ["the match of a scheduled tournament is not told from the others"]
    if body.count(LEAVE) != 1 or body.count(NOTICE) != 1:
        return ["the other rooms are not left as before"]
    at = body.index(STAY)
    end = body.find(END, at)
    if not at < end < body.index(NOTICE) < body.index(LEAVE):
        return ["the leave or its notice is reached in a scheduled tournament"]
    return []


def test_a_scheduled_tournaments_match_is_not_left():
    assert _problems(_body(_src("ApiClient.cs"), HEAD)) == []


@pytest.mark.parametrize("old,new", [
    ("if (GameStateWatcher.IsTournamentMatch && ", "if (false && "),
    ('.StartsWith("sct-", StringComparison.Ordinal)', ".Length > 0"),
    ("_banNoLeaveSaidIn = RoomIncarnation; callback(false); return; }", "_banNoLeaveSaidIn = RoomIncarnation; }"),
], ids=["no match is told apart", "every tournament room stays", "it runs on into the leave"])
def test_each_planted_fault_is_seen(old, new):
    body = _body(_src("ApiClient.cs"), HEAD)
    assert body.count(old) == 1, "the fault has nothing to change"
    assert _problems(body.replace(old, new))
