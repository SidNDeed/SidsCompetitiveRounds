"""The admin views over stored JSON, against a real PostgreSQL 16: a stored value that is no object marks only
its own record, and every per-record position of a view names the record it came from. The set-up is round rt's
(test_admin_cheat_page_rt_sv_g_db.py). Payloads are MADE UP; steam ids are synthetic."""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import card_evidence as ce  # noqa: E402
import combat_evidence as cbe  # noqa: E402
import identity_clock_evidence as ice  # noqa: E402
import seat_evidence as se  # noqa: E402
from test_admin_cheat_page_rt_sv_g_db import (  # noqa: E402,F401
    BIG, FULL, _find, _game, _view, live, seat_aggregate)




@pytest.fixture(autouse=True)
def _limit():
    old = sys.get_int_max_str_digits()
    sys.set_int_max_str_digits(4300)                 # the process default the server runs with
    yield
    sys.set_int_max_str_digits(old)


def _db(live, fn):
    async def go():
        async with live.sm() as db:
            got = await fn(db)
            await db.commit()
            return got
    return live.run(go())


# -- V27, V28, U3: the standalone views: every position names the listed record ----------------------------------

def _standalone(live, lane, key):
    view = se.admin_view if lane == "seat" else ice.ice_admin_view
    (g,) = _db(live, lambda db: view(db, stable_game_key=key))["games"]
    return g


@pytest.mark.parametrize("bad", ['"words"', "7", '{"made_up": 1}'], ids=["string", "number", "no-drift"])
def test_rv_28_the_seat_view_puts_the_healthy_aggregate_in_its_own_slot(live, bad):
    _s, _mid, key = _game(live, "seat", lo_payload=bad)          # lo's record is read first (lower id)
    g = _standalone(live, "seat", key)
    assert g["records"][0]["record_unreadable"] is True and "record_unreadable" not in g["records"][1], g["records"]
    comp = g["comparison"]
    assert comp["records"] == 1 and comp["aggregates"] == [None, seat_aggregate(FULL["seat"])], comp
    assert [c["victim_index"] for c in comp["case_table"]] == [1] and g["compared_records"] == [1], g


def test_rv_28_two_healthy_records_keep_their_slots_control(live):
    _s, _mid, key = _game(live, "seat")
    g = _standalone(live, "seat", key)
    comp = g["comparison"]
    agg = seat_aggregate(FULL["seat"])
    assert comp["aggregates"] == [agg, agg] and "compared_records" not in g
    assert [c["victim_index"] for c in comp["case_table"]] == [0, 1]


@pytest.mark.parametrize("bad", ['"words"', '{"made_up": 1, "big": %s}' % BIG], ids=["string", "undecodable"])
def test_rv_27_the_identity_view_puts_the_healthy_fit_at_its_own_index(live, bad):
    _s, _mid, key = _game(live, "identity_clock", lo_payload=bad)
    g = _standalone(live, "identity_clock", key)
    assert g["records"][0]["record_unreadable"] is True and "record_unreadable" not in g["records"][1]
    assert [f["seat_index"] for f in g["fits"]] == [1] and g["compared_records"] == [1], g
    # every point names the healthy record (index 1) or, for a point only the healthy record saw of its
    # partner (whose record was set aside), no record (identity_clock_measures: seat None); never index 0
    assert any(p["seat"] == 1 for p in g["points"]), g["points"]
    assert all(p["seat"] == 1 or (p["seat"] is None and p["own"] is None) for p in g["points"]), g["points"]


def test_rv_3_the_full_view_keeps_the_healthy_partner_of_a_record_without_drift(live):
    _s, mid, _key = _game(live, "seat", lo_payload='{"made_up": 1}')
    view, g, recs = _view(live, mid, "seat")
    assert recs[live.ids["slo"]].get("record_unreadable") is True
    assert "record_unreadable" not in recs[live.ids["shi"]] and view["records_unreadable"] == 1
    assert g["comparison"]["records"] == 1, g["comparison"]
    lo_at = [r["seat_steam_id"] for r in g["records"]].index(live.ids["slo"])
    assert g["comparison"]["aggregates"][lo_at] is None
    assert g["comparison"]["aggregates"][1 - lo_at] == seat_aggregate(FULL["seat"])


# -- V46, V47: the standalone card and combat views decode a finding's details once ------------------------------

@pytest.mark.parametrize("lane", ["card", "combat"])
def test_rv_46_47_a_stored_details_string_is_shown_as_that_string(live, lane):
    s, mid, key = _game(live, lane)
    _find(s, mid, lane, key, "r0rvsv05", '"{\\"items\\": [1]}"')
    _find(s, mid, lane, key, "r0rvsv06", '{"items": [%s]}' % BIG)
    _find(s, mid, lane, key, "r0rvsv07", '{"items": [2]}')
    view = ce.admin_view if lane == "card" else cbe.admin_view
    games = _db(live, lambda db: view(db, stable_game_key=key))["games"]
    shown = {f["rule_id"]: f for g in games for f in g["findings"]}
    assert shown["r0rvsv05"]["details"] == '{"items": [1]}', shown
    assert shown["r0rvsv06"]["details"] is None and shown["r0rvsv06"]["details_unreadable"] is True
    assert shown["r0rvsv07"]["details"] == {"items": [2]} and "details_unreadable" not in shown["r0rvsv07"]
