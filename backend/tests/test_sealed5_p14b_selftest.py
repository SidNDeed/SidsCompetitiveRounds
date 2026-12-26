"""A stored combat self-test case may hold an amended record (goes with P14b-review_rules.patch)."""

import json
import os
import sys
import time
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import combat_evidence_fixtures as fx  # noqa: E402
import review_rules as rr  # noqa: E402
from test_sealed5_p14_aim_source import _aim  # noqa: E402


def _run(rec):
    seen = []

    def evaluate_combat(records, budget=None):
        seen.extend(records)
        return {}, [], []
    stored = json.loads(json.dumps(rec, sort_keys=True))
    case = {"combat": [{"seat": fx.SEAT_A, "other": fx.SEAT_B, "rec": stored}], "fire": []}
    rr.run_combat_selftest(types.SimpleNamespace(evaluate_combat=evaluate_combat), [case], time.monotonic() + 60)
    return seen


@pytest.mark.parametrize("make", [fx.empty_record, lambda: fx.amend(fx.empty_record()),
                                  lambda: _aim(fx.empty_record())], ids=["layout", "first", "third"])
def test_p14b_a_case_of_each_amendment_is_read_in_the_wire_order(make):
    got, = _run(make())
    assert list(got["rec"]) == list(make()) and got["rec"] == make()


@pytest.mark.parametrize("key", ["a2h", "a2sum", "bsrc", "a3_tot"])
def test_p14b_a_case_without_a_key_its_caps_ask_for_is_refused(key):
    rec = _aim(fx.empty_record())
    del rec[key]
    with pytest.raises(rr.Refused):
        _run(rec)
