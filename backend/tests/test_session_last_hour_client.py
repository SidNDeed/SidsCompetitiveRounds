"""A match report that waits is sent in the last hour of a session too. The renewal is
due an hour before the end; when it fails, the session held is still good, and the report
goes out with it. A session that the server refused is dropped and carries nothing.

Nothing here compiles C#: the question that the outbox asks is read out of ApiClient.cs,
its answer out of SteamAuth.cs, and the answer is worked out for the minutes that matter.
"""
import pathlib
import re

from _cs_structure import code_of

PLUGIN = pathlib.Path(__file__).resolve().parents[2] / "plugin"
END = 86400.0
PASS = "private static IEnumerator OutboxPass()"
GATE = "SecureRouteRules.OutboxSendGate(CredentialedTransportAllowed(target), SteamAuth."
DROP = "public static void InvalidateSession()"
DROP_IF = "public static void InvalidateSessionIf(string token)"


def _src(name):
    return (PLUGIN / name).read_text(encoding="utf-8-sig").replace("\r\n", "\n")


def _goes_out(api, auth, minutes_left):
    """Whether the outbox sends a waiting report that many minutes before the end of the
    session held. That a session is held is part of the pattern: without it, no match."""
    asked = re.findall(re.escape(GATE) + r"(\w+)\)", code_of(api, PASS))
    assert len(asked) == 1, asked
    margin = re.search(r"static bool " + asked[0] + r" =>\s*!string\.IsNullOrEmpty\(SessionToken\)\s*"
                       r"&& Time\.realtimeSinceStartup < _sessionExpiresAt ([-+]) ([\d.]+)f;", auth)
    assert margin, "the question is not read: " + asked[0]
    return END - minutes_left * 60 < END + float(margin.group(1) + margin.group(2))


def _problems(api, auth):
    probs = []
    for minutes, want in ((120, True), (59, True), (30, True), (2, True), (0, False), (-5, False)):
        if _goes_out(api, auth, minutes) != want:
            probs.append("%d minutes left: %s" % (minutes, "held back" if want else "sent"))
    refresh = code_of(auth, "public static void MaybeRefresh()")
    if "if (HasFreshToken || !_latch.MayRequest) return;" not in refresh or "HasUsableToken" in refresh:
        probs.append("the renewal does not start an hour ahead")
    if "SessionToken = null;" not in code_of(auth, DROP) or "InvalidateSession();" not in code_of(auth, DROP_IF):
        probs.append("a refused session stays in use")
    return probs


def test_a_waiting_report_goes_out_in_the_last_hour():
    api, auth = _src("ApiClient.cs"), _src("SteamAuth.cs")
    assert _problems(api, auth) == []
    assert _problems(api.replace(GATE + "HasUsableToken", GATE + "HasFreshToken"), auth) == [
        "59 minutes left: held back", "30 minutes left: held back", "2 minutes left: held back"]
    for old, new in (("_sessionExpiresAt - 60f", "_sessionExpiresAt + 60f"),
                     ("if (HasFreshToken ||", "if (HasUsableToken ||"),
                     ("SessionToken = null;", "")):
        assert auth.count(old) == 1, old
        assert _problems(api, auth.replace(old, new)), "stayed green: " + old
