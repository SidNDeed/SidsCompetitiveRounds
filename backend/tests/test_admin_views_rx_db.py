"""The seat, combat and identity admin views against a real PostgreSQL 16: one seat's malformed record leaves the
other seat's view, and records naming different rooms are never paired. The set-up is round rt's
(test_admin_cheat_page_rt_sv_g_db.py). Payloads are MADE UP; the players are the set-up's own."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import combat_evidence as cbe  # noqa: E402
import identity_clock_evidence as ice  # noqa: E402
import seat_evidence as se  # noqa: E402
from test_admin_cheat_page_r2_G_db import Seed  # noqa: E402
from test_admin_cheat_page_rt_sv_g_db import (  # noqa: E402,F401  (live: the fixture)
    FINE, FULL, _game, _rec, live, seat_aggregate)


def _view(live, view, key):
    async def go():
        async with live.sm() as db:
            return await view(db, stable_game_key=key)
    (g,) = live.run(go())["games"]
    return g


def test_the_combat_view_keeps_the_healthy_seat(live):
    _s, _mid, key = _game(live, "combat", lo_payload='{"made_up": 1}')
    g = _view(live, cbe.admin_view, key)
    assert g["view_not_run"] is None and g["view"] is not None and g["view"]["records"] == 1, g["view_not_run"]
    assert sum(1 for r in g["records"] if r.get("record_unreadable")) == 1


def test_both_records_malformed_show_no_view_control(live):
    _s, _mid, key = _game(live, "combat", lo_payload='{"made_up": 1}', hi_payload='"words"')
    g = _view(live, cbe.admin_view, key)
    assert g["view"] is None and g["view_not_run"] == "record_unreadable"


def _unattached(live, same_room):
    s = Seed(live)
    key = "rxsv7_unattached"
    room_a, room_b = s.room(), s.room()
    _rec(s, "identity_clock", key, room_a, s.lo, s.hi, FINE["identity_clock"])
    _rec(s, "identity_clock", key, room_a if same_room else room_b, s.hi, s.lo, FINE["identity_clock"])
    s._do("INSERT INTO identity_clock_games (stable_game_key, pair_lo, pair_hi) VALUES (:k, :lo, :hi)",
          {"k": key, "lo": s.lo, "hi": s.hi})
    return key


def test_two_rooms_pair_nothing_in_the_identity_view(live):
    g = _view(live, ice.ice_admin_view, _unattached(live, same_room=False))
    assert g["paired_points"] == 0, g["paired_points"]


def test_one_room_pairs_in_the_identity_view_control(live):
    g = _view(live, ice.ice_admin_view, _unattached(live, same_room=True))
    assert g["paired_points"] > 0


def _unattached_seat(live, same_room):
    s = Seed(live)
    key = "rxsv7_unattached_seat"
    room_a, room_b = s.room(), s.room()
    _rec(s, "seat", key, room_a, s.lo, s.hi, FINE["seat"])
    _rec(s, "seat", key, room_a if same_room else room_b, s.hi, s.lo, FINE["seat"])
    return key


def test_two_rooms_are_not_compared_in_the_seat_view(live):
    """No match is attached and each seat names a room of its own: both records are listed, and the comparison is of
    the newer one alone."""
    g = _view(live, se.admin_view, _unattached_seat(live, same_room=False))
    comp = g["comparison"]
    assert g["attached"] is False and len(g["records"]) == 2
    assert comp["records"] == 1 and comp["evidence"] == "one_sided_legacy", comp
    assert comp["age_sum"] is None and "drift" not in comp
    assert g["compared_records"] == [1] and comp["aggregates"] == [None, seat_aggregate(FULL["seat"])]


def test_one_room_is_compared_in_the_seat_view_control(live):
    g = _view(live, se.admin_view, _unattached_seat(live, same_room=True))
    comp = g["comparison"]
    assert comp["records"] == 2 and comp["evidence"] == "two_records" and "drift" in comp
    assert "compared_records" not in g and all(comp["aggregates"])
