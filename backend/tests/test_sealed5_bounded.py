"""A finding cut to its bound keeps the names of the items it keeps."""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import seat_evidence as se  # noqa: E402


def _details(n):
    items = [{"n": i, "text": "x" * 90} for i in range(n)]
    return {"items": items, "subject_is_lo": [i % 3 == 0 for i in range(n)]}


def test_a_finding_under_the_bound_is_kept_as_it_is():
    det = _details(3)
    assert se.bounded_details(det) is det


def test_a_cut_finding_keeps_one_entry_per_item_it_keeps():
    out = se.bounded_details(_details(60))
    kept = len(out["items"])
    assert out["truncated"] is True and 0 < kept < 60
    assert out["subject_is_lo"] == [i % 3 == 0 for i in range(kept)]
    assert len(se._dumps(out)) <= 2048
    one_more = {"items": _details(60)["items"][:kept + 1], "truncated": True,
                "subject_is_lo": _details(60)["subject_is_lo"][:kept + 1]}
    assert len(se._dumps(one_more)) > 2048                       # no more was cut than needed


def test_a_finding_of_the_other_kinds_is_cut_as_before():
    """It gains no list that it did not have, and its notes stay whole."""
    items = _details(60)["items"]
    out = se.bounded_details({"items": items, "notes": ["n"]})
    assert set(out) == {"items", "truncated", "notes"} and 0 < len(out["items"]) < 60
    assert out["notes"] == ["n"] and len(se._dumps(out)) <= 2048
    assert set(se.bounded_details({"items": items})) == {"items", "truncated"}
