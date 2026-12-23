"""Two small rules of ApiClient.cs, read from its text.

The answer "this opponent is banned" leaves only the room in which the question was
asked. When the player is in another room by then (or in the same one a second time),
nothing is left and nothing is said, and the asker still gets its one answer.

The two names in the address of series/preflight are written for an address: a name
with & or # or a TAB arrives at the server as it is."""
from test_ffa_start_client import _body, _src

HEAD = "public static void CheckOpponentRanked(string steamId, Action<bool> callback)"
KEPT = "int askedIn = RoomIncarnation;"
SENT = "Plugin.Instance.StartCoroutine(GetRequest("
OTHER_ROOM = "if (data.banned && askedIn != RoomIncarnation) { callback(false); return; }"
BANNED = "if (data.banned) {"
LEAVE = "Photon.Pun.PhotonNetwork.LeaveRoom();"
MY = "&p1_name={UnityEngine.Networking.UnityWebRequest.EscapeURL(myName)}"
OPP = "&p2_name={UnityEngine.Networking.UnityWebRequest.EscapeURL(oppName)}"


def _ban_room(src):
    body = _body(src, HEAD)
    order = [KEPT, SENT, OTHER_ROOM, BANNED, LEAVE]
    for part in order:
        assert body.count(part) == 1, (part, body.count(part))
    at = [body.index(part) for part in order]
    assert at == sorted(at), "the room is not asked for before the leave: %s" % at


def _names(src):
    assert src.count("&p1_name=") == 1 and src.count("&p2_name=") == 1
    assert MY in src, "the own name is not written for an address"
    assert OPP in src, "the opponent's name is not written for an address"


def _swap(old, new):
    def change(src):
        assert src.count(old) == 1, (old, src.count(old))
        return src.replace(old, new)
    return change


def _check(claim, mutation, control):
    """Holds on the text, does not hold with the fault, holds with a change that is none."""
    src = _src("ApiClient.cs")
    claim(src)
    bad = mutation(src)
    assert bad != src, "the fault changed nothing"
    try:
        claim(bad)
    except AssertionError:
        pass
    else:
        raise AssertionError("the planted fault stayed green")
    same = control(src)
    assert same != src, "the control changed nothing"
    claim(same)


NOTE = _swap(KEPT, KEPT + "   // a note")
NOTE_NAMES = _swap("&p1_name=", "&x=1&p1_name=")


def test_a_ban_answer_leaves_only_the_room_of_the_question():
    _check(_ban_room, _swap("data.banned && askedIn != RoomIncarnation", "data.banned && false"), NOTE)


def test_the_room_is_noted_before_the_question_goes_out():
    read = "var data = JsonUtility.FromJson<ModCheckResponse>(response);"

    def noted_with_the_answer(src):
        return _swap(read, read + " " + KEPT)(_swap(KEPT, "")(src))

    _check(_ban_room, noted_with_the_answer, NOTE)


def test_the_own_name_is_written_for_an_address():
    _check(_names, _swap(MY, "&p1_name={Escape(myName)}"), NOTE_NAMES)


def test_the_opponents_name_is_written_for_an_address():
    _check(_names, _swap(OPP, "&p2_name={Escape(oppName)}"), NOTE_NAMES)
