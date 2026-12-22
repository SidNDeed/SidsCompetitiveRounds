"""The suspected_macro text of flag_evidence.flag_payload, no database: the match's local_macro_* columns are the
reporter's own input, so they stand in for a missing value only in a flag about the reporter. Ids are MADE UP."""
from collections import defaultdict

import pytest

import flag_evidence

REPORTER, OPPONENT = "1000000000009601", "1000000000009602"
# the reporter's own row values, each a number that stands nowhere else in the text
LOCAL = {"local_macro_suspect_seconds": 4141, "local_macro_peak_kps": 5151, "local_macro_peak_cps": 6161,
         "local_macro_peak_eps": 7171, "local_macro_timeline": "8181:12:15,9191:14:16"}
LOCAL_SHOWN = ("4141", "5151", "6161", "7171", "8181s", "9191s")
NOT_KEPT = "Per-second KPS/CPS windows were not recorded by this client version."
LEGACY = "Legacy telemetry proves every counted one-second window met the 25 events/s threshold"
TOTALS = "The report holds totals only for this player: each counted one-second window met the 25 events/s threshold"


def _summary(details, reporter=REPORTER, local=LOCAL):
    row = defaultdict(lambda: None)
    row.update({"id": "f1", "match_id": "m1", "discord_evidence_revision": 1, "flag_reason": "suspected_macro",
                "flag_details": details, "p1_steam_id": REPORTER, "p2_steam_id": OPPONENT, "p1_name": "Made Up One",
                "p2_name": "Made Up Two", "reporter_steam_id": reporter}, **local)
    return flag_evidence.flag_payload(row)["evidence_summary"]


def _details(suspect, **over):
    """A flag as main.py writes it: 11 suspect seconds, the peaks 21, 9 and 30."""
    return dict({"suspect_steam": suspect, "reporter_steam": suspect, "macro_suspect_seconds": 11,
                 "peak_keys_per_second": 21, "peak_clicks_per_second": 9, "peak_events_per_second": 30,
                 "suspect_windows": "", "threshold_events_per_second": 25, "evidence_source": "made-up source"}, **over)


def test_the_opponents_flag_without_windows_shows_none_of_the_reporters_input():
    said = _summary(_details(OPPONENT))
    assert said.startswith("Suspect %s (made-up source): 11 suspect second(s)" % OPPONENT)
    assert "peaks KPS/CPS/total = 21/9/30." in said
    assert "Windows: " + NOT_KEPT in said and TOTALS in said and LEGACY not in said
    assert [x for x in LOCAL_SHOWN if x in said] == []


def test_the_opponents_missing_numbers_are_not_recorded():
    said = _summary({"suspect_steam": OPPONENT})
    assert ": not recorded suspect second(s)" in said
    assert "peaks KPS/CPS/total = not recorded/not recorded/not recorded." in said
    assert "Windows: " + NOT_KEPT in said and TOTALS not in said and LEGACY not in said
    assert [x for x in LOCAL_SHOWN if x in said] == []


def test_the_opponents_own_windows_are_shown():
    said = _summary(_details(OPPONENT, suspect_windows="33:20:8"))
    assert "Windows: 33s: 20 KPS + 8 CPS = 28/s" in said and said.endswith("28/s")


def test_the_reporters_own_flag_without_windows_falls_back_to_the_match():
    said = _summary(_details(REPORTER))
    assert "Windows: 8181s: 12 KPS + 15 CPS = 27/s; 9191s: 14 KPS + 16 CPS = 30/s" in said
    assert "11 suspect second(s)" in said and "= 21/9/30." in said
    assert LEGACY not in said and TOTALS not in said


@pytest.mark.parametrize("details", [{"reporter_steam": REPORTER}, {"suspect_steam": REPORTER}])
def test_a_legacy_flag_about_the_reporter_reads_the_match(details):
    said = _summary(details)
    assert "4141 suspect second(s)" in said and "= 5151/6161/7171." in said and "Windows: 8181s: " in said


def test_a_legacy_total_about_the_reporter_keeps_its_note():
    said = _summary({"reporter_steam": REPORTER, "macro_suspect_seconds": 12}, local={})
    assert "12 suspect second(s)" in said and NOT_KEPT + " " + LEGACY in said and TOTALS not in said


@pytest.mark.parametrize("reporter", [None, ""])
@pytest.mark.parametrize("details", [{"reporter_steam": REPORTER}, {}])
def test_without_a_reporter_nothing_stands_in(reporter, details):
    said = _summary(details, reporter=reporter)
    assert ": not recorded suspect second(s)" in said and "= not recorded/not recorded/not recorded." in said
    assert "Windows: " + NOT_KEPT in said
    assert [x for x in LOCAL_SHOWN if x in said] == []
