"""A stored combat record that carries the health of a death is judged by its own
form: whole as sent, and with a fault named when a value is outside its bound."""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import combat_evidence as ce  # noqa: E402
import combat_evidence_fixtures as fx  # noqa: E402
import combat_measures as cm  # noqa: E402


def _health(*extra):
    rec = fx.amend(fx.r_sections_pair()[0])
    rec["caps"] |= cm.CAPS_HEALTH
    for key in cm.DEATH_LISTS:
        rec[key] = [list(r) + list(extra) for r in rec[key]]
    return rec


def test_a_stored_record_with_health_has_no_fault():
    for extra in ((919765, 975000, 0, 0), (-2147483648, -2147483648, 1, 1)):
        rec = _health(*extra)
        cm.check_record(rec)
        assert ce.combat_record_fault(rec) is None


def test_a_stored_record_with_a_bad_health_value_names_the_death_list():
    assert ce.combat_record_fault(_health(919765, 975000, 0, 2)) == "bd_s"


def test_a_record_without_health_is_judged_as_before():
    rec = fx.amend(fx.r_sections_pair()[0])
    assert ce.combat_record_fault(rec) is None
    rec["bd_s"] = [r + [1, 1, 0, 0] for r in rec["bd_s"]]
    assert ce.combat_record_fault(rec) == "bd_s"
