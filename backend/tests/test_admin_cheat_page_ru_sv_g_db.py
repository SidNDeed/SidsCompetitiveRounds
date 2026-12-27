"""Round ru, lane SV3 against a real PostgreSQL 16: the full game view's
records, each read alone against its own lane's field checks (U3, U11), and
the positions of the records it compared (U10). The set-up is round rt's
(test_admin_cheat_page_rt_sv_g_db.py), imported whole. Each test named
test_ru_<n>_... is the proof of finding U<n> (line n + 1 of codex-ru/ru.out).
Payloads are MADE UP; steam ids are synthetic."""
import os
from datetime import timedelta
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp  # noqa: E402
from test_admin_cheat_page_rt_sv_g_db import (  # noqa: E402,F401  (live: the module fixture)
    FINE, FULL, _game, _view, live, seat_aggregate, whole)

# rw SV5: ONE stored shape check per record type reads the whole record, so each record below is a whole
# fixture record with the field under test replaced (a partial object would be faulty for a missing key)


# -- U11: a numeric point list is an unreadable record, never an empty list ------------------------------------

def test_ru_11_a_numeric_point_list_is_counted_unreadable(live):
    _s, mid, _key = _game(live, "identity_clock", hi_payload=whole("identity_clock", pt_s=0))
    view, _g, recs = _view(live, mid, "identity_clock")
    assert recs[live.ids["shi"]]["record"] == dict(FULL["identity_clock"], pt_s=0)
    assert recs[live.ids["shi"]].get("record_unreadable") is True, recs[live.ids["shi"]]
    assert "record_unreadable" not in recs[live.ids["slo"]] and view["records_unreadable"] == 1


def test_ru_11_an_empty_point_list_is_readable_control(live):
    _s, mid, _key = _game(live, "identity_clock", hi_payload=whole("identity_clock", pt_s=[], pt_o=[]))
    view, _g, recs = _view(live, mid, "identity_clock")
    assert recs[live.ids["shi"]]["record"]["pt_s"] == []
    assert "record_unreadable" not in recs[live.ids["shi"]] and view["records_unreadable"] == 0


# -- U3: one seat record outside its field check costs itself alone --------------------------------------------

def test_ru_3_the_healthy_partner_stays_in_the_seat_comparison(live):
    _s, mid, _key = _game(live, "seat", lo_payload=whole("seat", drift=7))
    view, g, recs = _view(live, mid, "seat")
    assert recs[live.ids["slo"]].get("record_unreadable") is True
    assert "record_unreadable" not in recs[live.ids["shi"]]
    assert view["records_unreadable"] == 1 and g["comparison"]["records"] == 1, g["comparison"]


# -- U10: positions computed over the compared records name each record's own index ----------------------------

def _identity_view(room, mark):
    return {"games": [{"attach_key": room,
                       "records": [{"attach_key": mark, "seat_steam_id": "A"},
                                   {"attach_key": room, "seat_steam_id": "B"}],
                       "fits": [{"seat_index": 0, "slope": 1}], "points": [{"seat": 0, "t": 5}]}]}


def test_ru_10_the_survivors_fit_and_points_name_its_own_index():
    # rv: the identity view moves its positions to the listed records itself (seat_evidence.own_record_positions);
    # restoring the record set aside moves them no further
    room, mark = "ru_room", "ru_mark_1"
    view = _identity_view(room, mark)
    view["games"][0].update(fits=[{"seat_index": 1, "slope": 1}], points=[{"seat": 1, "t": 5}])
    out = {mark: {"id": 11, "attach_key": room, "payload": {"pt_s": 0}}}
    got = cp._cp_asides(view, out, room, "identity_clock", [(11, room, "a"), (12, room, "b")])
    (g,) = got["games"]
    assert [r["seat_steam_id"] for r in g["records"]] == ["A", "B"]
    assert g["records"][0]["record_unreadable"] is True and "record_unreadable" not in g["records"][1]
    assert g["fits"] == [{"seat_index": 1, "slope": 1}] and g["points"] == [{"seat": 1, "t": 5}], g


def test_ru_10_seat_aggregates_keep_one_slot_per_record(live):
    # rv: end to end through the full view: the record set aside keeps its slot, null
    _s, mid, _key = _game(live, "seat", lo_payload=whole("seat", drift=7))
    _view_, g, _recs = _view(live, mid, "seat")
    comp = g["comparison"]
    lo_at = 0 if g["records"][0].get("record_unreadable") else 1
    assert comp["aggregates"][lo_at] is None and comp["aggregates"][1 - lo_at] == seat_aggregate(FULL["seat"]), comp
    assert [c["victim_index"] for c in comp["case_table"]] == [1 - lo_at], comp


# the partner record these tests keep fits its lane's one stored shape check
assert all(cp.cp_record_fault(lane, __import__("json").loads(FINE[lane])) is None for lane in FINE)


# -- U40: the compatibility rows a view lists are one fixed set, in one order ----------------------------------

def test_ru_40_compat_rows_of_one_time_are_listed_by_id_newest_first(live):
    import seat_evidence as se
    s, _mid, key = _game(live, "seat")
    s._do("DELETE FROM client_compat_events WHERE player_id IN (:a, :b)", {"a": s.lo, "b": s.hi})
    shown = 2 * se.COMPAT_ROWS_SHOWN            # the newest of each of the two
    n = shown + 6
    for i in range(n):
        s._do("INSERT INTO client_compat_events (player_id, mod_version, hour_bucket, received_at) "
              "VALUES (:p, :v, :h, :t)", {"p": s.lo if i % 2 else s.hi, "v": "ru.%02d" % i,
                                          "h": s.ended - timedelta(hours=i), "t": s.ended})

    async def view():
        async with live.sm() as db:
            return await se.admin_view(db, stable_game_key=key)
    got = [c["mod_version"] for c in live.run(view())["games"][0]["compat"]]
    assert got == ["ru.%02d" % i for i in range(n - 1, n - 1 - shown, -1)], got


def test_one_players_plugin_checks_do_not_push_out_the_other_players(live):
    import seat_evidence as se
    s, _mid, key = _game(live, "seat")
    s._do("DELETE FROM client_compat_events WHERE player_id IN (:a, :b)", {"a": s.lo, "b": s.hi})
    n = se.COMPAT_ROWS_SHOWN + 2
    for i, who in enumerate([s.hi] + [s.lo] * n):                 # the other player's one check is the oldest
        s._do("INSERT INTO client_compat_events (player_id, mod_version, hour_bucket, received_at) "
              "VALUES (:p, :v, :h, :h)", {"p": who, "v": "ru.%02d" % i, "h": s.ended + timedelta(hours=i)})

    async def view():
        async with live.sm() as db:
            return await se.admin_view(db, stable_game_key=key)
    got = [c["mod_version"] for c in live.run(view())["games"][0]["compat"]]
    assert got == ["ru.%02d" % i for i in range(n, n - se.COMPAT_ROWS_SHOWN, -1)] + ["ru.00"], got
