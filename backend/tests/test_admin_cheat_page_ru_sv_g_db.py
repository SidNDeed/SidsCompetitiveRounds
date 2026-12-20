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
from test_admin_cheat_page_rt_sv_g_db import FINE, _game, _view, live  # noqa: E402,F401  (live: the module fixture)


# -- U11: a numeric point list is an unreadable record, never an empty list ------------------------------------

def test_ru_11_a_numeric_point_list_is_counted_unreadable(live):
    _s, mid, _key = _game(live, "identity_clock", hi_payload='{"pt_s": 0}')
    view, _g, recs = _view(live, mid, "identity_clock")
    assert recs[live.ids["shi"]]["record"] == {"pt_s": 0}
    assert recs[live.ids["shi"]].get("record_unreadable") is True, recs[live.ids["shi"]]
    assert "record_unreadable" not in recs[live.ids["slo"]] and view["records_unreadable"] == 1


def test_ru_11_an_empty_point_list_is_readable_control(live):
    _s, mid, _key = _game(live, "identity_clock", hi_payload='{"pt_s": []}')
    view, _g, recs = _view(live, mid, "identity_clock")
    assert "record_unreadable" not in recs[live.ids["shi"]] and view["records_unreadable"] == 0


# -- U3: one seat record outside its field check costs itself alone --------------------------------------------

def test_ru_3_the_healthy_partner_stays_in_the_seat_comparison(live):
    _s, mid, _key = _game(live, "seat", lo_payload='{"drift": 7}')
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
    room, mark = "ru_room", "ru_mark_1"
    out = {mark: {"id": 11, "attach_key": room, "payload": {"pt_s": 0}}}
    got = cp._cp_asides(_identity_view(room, mark), out, room, "identity_clock", [(11, room), (12, room)])
    (g,) = got["games"]
    assert [r["seat_steam_id"] for r in g["records"]] == ["A", "B"]
    assert g["records"][0]["record_unreadable"] is True and "record_unreadable" not in g["records"][1]
    assert g["fits"] == [{"seat_index": 1, "slope": 1}] and g["points"] == [{"seat": 1, "t": 5}], g


def test_ru_10_the_second_record_set_aside_moves_nothing_control():
    room, mark = "ru_room", "ru_mark_2"
    view = _identity_view(room, mark)
    view["games"][0]["records"].reverse()
    out = {mark: {"id": 12, "attach_key": room, "payload": {"pt_s": 0}}}
    got = cp._cp_asides(view, out, room, "identity_clock", [(11, room), (12, room)])
    (g,) = got["games"]
    assert g["fits"] == [{"seat_index": 0, "slope": 1}] and g["points"] == [{"seat": 0, "t": 5}], g


def test_ru_10_seat_aggregates_keep_one_slot_per_record():
    room, mark = "ru_room", "ru_mark_3"
    view = {"games": [{"attach_key": room,
                       "records": [{"attach_key": mark}, {"attach_key": room}],
                       "comparison": {"records": 1, "aggregates": [{"n": 4}],
                                      "case_table": [{"victim_index": 0, "k": 1}]}}]}
    out = {mark: {"id": 21, "attach_key": room, "payload": {"drift": 7}}}
    got = cp._cp_asides(view, out, room, "seat", [(21, room), (22, room)])
    comp = got["games"][0]["comparison"]
    assert comp["aggregates"] == [None, {"n": 4}] and comp["case_table"] == [{"victim_index": 1, "k": 1}], comp


assert FINE["seat"] == '{"drift": [3, 0, 0]}'          # the partner record these tests keep fits its check


# -- U40: the compatibility rows a view lists are one fixed set, in one order ----------------------------------

def test_ru_40_compat_rows_of_one_time_are_listed_by_id_newest_first(live):
    import seat_evidence as se
    s, _mid, key = _game(live, "seat")
    s._do("DELETE FROM client_compat_events WHERE player_id IN (:a, :b)", {"a": s.lo, "b": s.hi})
    n = se.COMPAT_ROWS_SHOWN + 6
    for i in range(n):
        s._do("INSERT INTO client_compat_events (player_id, mod_version, hour_bucket, received_at) "
              "VALUES (:p, :v, :h, :t)", {"p": s.lo if i % 2 else s.hi, "v": "ru.%02d" % i,
                                          "h": s.ended - timedelta(hours=i), "t": s.ended})

    async def view():
        async with live.sm() as db:
            return await se.admin_view(db, stable_game_key=key)
    got = [c["mod_version"] for c in live.run(view())["games"][0]["compat"]]
    assert got == ["ru.%02d" % i for i in range(n - 1, n - 1 - se.COMPAT_ROWS_SHOWN, -1)], got
