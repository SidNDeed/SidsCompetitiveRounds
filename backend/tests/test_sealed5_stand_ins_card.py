"""A phase whose picker the client did not know names no player."""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import card_measures as cm  # noqa: E402
import card_revision_kit as k  # noqa: E402


def _phases(rec):
    cm.check_record(rec)
    return k.view([("a", "b", rec)])["phases"]


def test_an_unknown_picker_is_no_player():
    rec = k.fixture_record("full_game")
    assert [r["b4.ph.role"] for r, _m in _phases(rec)] == [0, 1, 1, 0]
    rec["ph"][2][1] = -1
    rows = _phases(rec)
    assert [r["b4.ph.role"] for r, _m in rows] == [0, 1, None, 0]
    assert [r["b4.ph.picker"] for r, _m in rows] == [0, 0, None, 0]     # not judged, as before
    assert rows[2][1]["w"] == -1                                         # the stored value, in the row's own note
