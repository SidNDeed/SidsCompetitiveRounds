"""A leave of a started 2v2 or 1v2 lobby whose request ended with its room is sent
again. The object that runs the request can go with the room, and then no answer clears
the mark "a leave is under way"; while it stood, the tick sent nothing and the queues of
that mode stayed closed until a restart. A time bound ends the mark, in both places that
read it, and it is longer than the request can take."""
import pathlib
import re

from _cs_structure import code_of

API = pathlib.Path(__file__).resolve().parents[2] / "plugin" / "ApiClient.cs"
SEND = "private void DirectQueueLeave(string fenceSeriesId = null)"
CLIENT = "class HostLobbyClient"
POST = "private static IEnumerator PostRequestWithRetryAnswered("
TICK_ASKS = ("if (queueLeaveIntent && !(queueLeaveInFlight && Time.realtimeSinceStartup - queueLeaveAt <= LEAVE_STUCK_TIMEOUT) "
             "&& Time.realtimeSinceStartup >= queueLeaveRetryAt) DirectQueueLeave();")
SEND_ASKS = ("if (queueLeaveInFlight && Time.realtimeSinceStartup - queueLeaveAt > LEAVE_STUCK_TIMEOUT) "
             "queueLeaveInFlight = false; if (queueLeaveInFlight) return;")
BOUND = "&& !(queueLeaveInFlight && Time.realtimeSinceStartup - queueLeaveAt <= LEAVE_STUCK_TIMEOUT)"


def _flat(src, signature):
    return " ".join(code_of(src, signature).split())


def _problems(src):
    probs = []
    send, client, post = _flat(src, SEND), _flat(src, CLIENT), _flat(src, POST)
    if client.count(TICK_ASKS) != 1:
        probs.append("the tick does not send a lost leave again")
    if send.count(SEND_ASKS) != 1:
        probs.append("the sender keeps the mark of a lost leave")
    bound = float(re.search(r"const float LEAVE_STUCK_TIMEOUT = ([\d.]+)f;", src).group(1))
    limit = float(re.search(r"request\.timeout = (\d+);", post).group(1))
    tries, pause = re.search(r"maxRetries: (\d+), retryDelay: ([\d.]+)f\)\);", send).groups()
    if bound <= int(tries) * limit + (int(tries) - 1) * float(pause):
        probs.append("the bound ends a leave that can still be answered")
    return probs


def test_a_lost_leave_is_sent_again():
    src = API.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    assert _problems(src) == []
    for old, new in ((BOUND, "&& !queueLeaveInFlight"),
                     ("queueLeaveAt > LEAVE_STUCK_TIMEOUT", "queueLeaveAt > 30f"),
                     ("const float LEAVE_STUCK_TIMEOUT = 45f;", "const float LEAVE_STUCK_TIMEOUT = 30f;")):
        assert src.count(old) == 1, old
        assert _problems(src.replace(old, new)), "stayed green: " + new
