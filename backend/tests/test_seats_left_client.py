"""The client's half of `seats_left`: every 2v2 leave report says how many
fighters were still in the room at that leave. The word is SeatsLeft's, executed
by the client rules harness (suite "seatsleft"); what is checked here is that the
one address carries it once, outside the signature, and that both senders give
the number of the leave itself.
"""
import pathlib

from test_client_rules_harness import _suites, harness_run  # noqa: F401  (the fixture that runs the harness)

PLUGIN = pathlib.Path(__file__).resolve().parents[2] / "plugin"
FILES = ("ApiClient.cs", "Plugin.cs", "RoomActors.cs")

SIGNED = 'ComputeHmacHex($"{reporterSteamId}:{seriesId}:{dcPlayerSteamId}:dc")'
WORD = "                         SeatsLeft.Word(seatsLeft) +\n"
PROMPT = "plan.ObservedRoom, false, plan.FightersLeft);"
READABLE = "if (census1[i].Sid >= 0 && census1[i].Team >= 0) readable++;"
SURE = "FightersLeft = SeatsLeft.Sure(survivors.Count, readable),"
WATCH = "ApiClient.ReportTeamSeriesDc(series, reporter, dc, 0, 0, room, true, _watchSeats);"


def _texts():
    return {f: (PLUGIN / f).read_text(encoding="utf-8-sig").replace("\r\n", "\n") for f in FILES}


def _problems(t):
    probs = []
    api, plug, watch = (t[f] for f in FILES)
    at = api.index("public static void ReportTeamSeriesDc(")
    body = api[at:api.index("private static IEnumerator SendTeamSeriesDcReport(", at)]
    if body.count(WORD) != 1 or api.count("SeatsLeft.Word(") != 1:
        probs.append("the address does not carry the word once")
    if body.count(SIGNED) != 1:
        probs.append("the signed part is not the old one")
    if plug.count(PROMPT) != 1:
        probs.append("the prompt report does not give the number")
    if plug.count(READABLE) != 1 or plug.count(SURE) != 1 or plug.count("FightersLeft = ") != 1:
        probs.append("a seat nobody can name is counted")
    if watch.count(WATCH) != 1:
        probs.append("the watching seat's report does not give the number")
    if watch.count("_watchSeats = fighterSeats.Count;") != 1:
        probs.append("the watch does not keep the number of the leave")
    if watch.count("_watchRoom = null; _watchSeats = 0;") != 1:
        probs.append("the number outlives its room")
    return probs


def test_both_reports_say_how_many_were_left():
    t = _texts()
    assert _problems(t) == []
    for f, old, new in (
        ("ApiClient.cs", WORD, ""),
        ("ApiClient.cs", SIGNED, SIGNED.replace(':dc")', ':dc:{seatsLeft}")')),
        ("Plugin.cs", PROMPT, "plan.ObservedRoom, false);"),
        ("Plugin.cs", SURE, "FightersLeft = survivors.Count,"),
        ("Plugin.cs", READABLE, "readable++;"),
        ("RoomActors.cs", WATCH, WATCH.replace(", _watchSeats", "")),
        ("RoomActors.cs", "_watchSeats = fighterSeats.Count;", "_watchSeats = 3;"),
        ("RoomActors.cs", "_watchRoom = null; _watchSeats = 0;", "_watchRoom = null;"),
    ):
        assert t[f].count(old) == 1, old
        assert _problems(dict(t, **{f: t[f].replace(old, new)})), "stayed green: " + (new or old)


def test_the_word_runs_in_the_harness(harness_run):  # noqa: F811
    suites = _suites(harness_run)
    assert "seatsleft" in suites, "the SeatsLeft suite did not report"
    assert suites["seatsleft"] == (11, 0, "PASS"), harness_run.stdout[-2000:]
