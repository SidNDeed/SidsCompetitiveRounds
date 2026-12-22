"""Round rt, lane SV, the full game view over the four real admin views and a
real PostgreSQL 16: stored integers too long to convert (T10), stored evidence
of the wrong JSON type (T13) and the one decoding of a stored string (T14).

The set-up is lane G's (test_admin_cheat_page_r2_G_db.py), imported whole.
Rules, players and keys are MADE UP.
"""

import hashlib
import json
import os
import sys

import pytest
from sqlalchemy import event

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp  # noqa: E402
from test_admin_cheat_page_r2_G_db import (  # noqa: E402,F401  (live: the module fixture)
    EVIDENCE, EXTRA, LANES, R_ONE, R_TWO, REV, Seed, _get, live)

BIG = "9" * 5000


def _whole(lane):
    """A whole fixture record of `lane`, one its stored shape check accepts (rw SV5: ONE stored shape
    check per record type reads every key, so a partial object is a faulty record)."""
    import card_revision_kit as ck
    import combat_evidence_fixtures as cbf
    import identity_clock_fixtures as icf
    import seat_evidence_fixtures as sfx
    return {"seat": sfx.base_record, "identity_clock": icf.base_record, "combat": cbf.empty_record,
            "card": lambda: ck.fixture_record("full_game")}[lane]()


FULL = {lane: _whole(lane) for lane in LANES}
FINE = {lane: json.dumps(FULL[lane]) for lane in LANES}
# the seat record's event lists (seat_evidence.LIST_ORDER), written out: a seat view's aggregate is the
# record without them
SEAT_LISTS = ("blk_sent", "hit_recv", "blk_recv", "hit_sent", "age_b")


def seat_aggregate(rec):
    """The seat comparison's aggregate of a readable record: every field but its event lists."""
    return {k: v for k, v in rec.items() if k not in SEAT_LISTS}


def whole(lane, **over):
    """FINE[lane] with the fields `over` replaced, as stored JSON text."""
    return json.dumps(dict(FULL[lane], **over))


def _rec(s, lane, key, room, seat, other, payload):
    """One evidence row; `payload` is the jsonb value's own JSON text."""
    col, val = ((", " + EXTRA[lane][0], ", " + EXTRA[lane][1]) if EXTRA[lane] else ("", ""))
    s._do("INSERT INTO %s (stable_game_key, attach_key, seat_player_id, other_player_id%s, payload, "
          " payload_sha256, received_at) VALUES (:k, :r, :s, :o%s, CAST(:p AS jsonb), :h, :t)"
          % (EVIDENCE[lane], col, val),
          {"k": key, "r": room, "s": seat, "o": other, "p": payload,
           "h": hashlib.sha256(payload.encode()).hexdigest(), "t": s.ended})


def _game(live, lane, lo_payload=None, hi_payload=None):
    """One game with both seats' records in `lane`, attached to it."""
    s = Seed(live)
    room, key = s.room(), "rtsv_%s" % lane
    mid = s.match(room=room)
    _rec(s, lane, key, room, s.lo, s.hi, lo_payload or FINE[lane])
    _rec(s, lane, key, room, s.hi, s.lo, hi_payload or FINE[lane])
    s.game(lane, key, mid)
    if lane == "combat":
        s._do("UPDATE combat_games SET attach_key = :r", {"r": room})
    return s, mid, key


def _find(s, mid, lane, key, rule, details):
    dedup = cp.view_finding_key(lane, key, str(s.lo), str(s.hi))
    return int(s._do(
        "INSERT INTO seat_evidence_findings (scope, domain, dedup_key, rule_id, rules_rev, match_id, details, "
        " computed_at, changed_at) VALUES ('game', :dom, :dk, :r, :rev, :m, CAST(:d AS jsonb), :t, :t) RETURNING id",
        {"dom": lane if lane in ("card", "combat") else "seat", "dk": dedup, "r": rule, "rev": REV, "m": mid,
         "d": details, "t": s.now}))


def _view(live, mid, lane):
    view = _get(live, "game", match_id=mid, full="1")["views"][lane]
    assert "error" not in view, (lane, view)
    (g,) = view["games"]
    return view, g, {r["seat_steam_id"]: r for r in g["records"]}


# -- T10: an integer too long for the driver's decoder never reaches it ---------------------------------------

@pytest.mark.parametrize("lane", LANES)
def test_rt_10_an_overlong_stored_integer_leaves_the_lane_and_its_findings_shown(live, lane):
    s, mid, key = _game(live, lane, hi_payload=FINE[lane][:-1] + ', "big": %s}' % BIG)
    _find(s, mid, lane, key, R_ONE, '{"items": [{"ms": %s}]}' % BIG)
    _find(s, mid, lane, key, R_TWO, '{"items": [{"ms": 4}]}')
    view, g, recs = _view(live, mid, lane)
    shown = {f["rule_id"]: f["details"] for f in g["findings"]}
    assert shown == {R_ONE: {"items": [{"ms": None}]}, R_TWO: {"items": [{"ms": 4}]}}
    # the overlong integer is shown as null; the key it sits under is outside the record's layout, so
    # that record is faulty (rw SV5: no other key) and marked, alone: its whole partner stays readable
    assert recs[live.ids["shi"]]["record"] == dict(FULL[lane], big=None)
    assert recs[live.ids["shi"]]["record_unreadable"] is True
    assert recs[live.ids["slo"]]["record"] == FULL[lane] and "record_unreadable" not in recs[live.ids["slo"]]
    assert view["records_unreadable"] == 1


def test_rt_10_no_statement_of_a_view_hands_the_driver_a_json_column(live, monkeypatch):
    # every column a view's statement returns, by its type: 114 json, 3802 jsonb. card_pool_registry.census is
    # the server's own validated dump (card_evidence.register_census), not evidence
    on, seen, n = [False], set(), [0]
    real = cp.lane_views

    async def watched(*a, **k):
        on[0] = True
        try:
            return await real(*a, **k)
        finally:
            on[0] = False

    def after(conn, cursor, statement, params, context, executemany):
        if on[0] and cursor.description:
            n[0] += 1
            seen.update(c[0] for c in cursor.description if c[1] in (114, 3802))
    monkeypatch.setattr(cp, "lane_views", watched)
    engine = live.sm.kw["bind"].sync_engine
    event.listen(engine, "after_cursor_execute", after)
    try:
        for lane in LANES:
            _s, mid, _key = _game(live, lane)
            _view(live, mid, lane)
    finally:
        event.remove(engine, "after_cursor_execute", after)
    assert n[0] > 20 and seen <= {"census"}, (n[0], seen)


# -- T13: a stored value of the wrong JSON type costs its own record --------------------------------------------

@pytest.mark.parametrize("payload", ['"plain made-up words"', '"null"', "null", "[1, 2]", "5"],
                         ids=["words", "string-null", "null", "list", "number"])
@pytest.mark.parametrize("lane", LANES)
def test_rt_13_a_record_that_is_no_object_is_shown_as_stored_and_the_lane_stays(live, lane, payload):
    s, mid, key = _game(live, lane, hi_payload=payload)
    _find(s, mid, lane, key, R_ONE, '{"items": [{"ms": 4}]}')
    view, g, recs = _view(live, mid, lane)
    bad, good = recs[live.ids["shi"]], recs[live.ids["slo"]]
    assert bad["record"] == json.loads(payload) and bad["record_unreadable"] is True, bad
    assert good["record"] == FULL[lane] and "record_unreadable" not in good
    assert view["records_unreadable"] == 1 and [f["rule_id"] for f in g["findings"]] == [R_ONE]


@pytest.mark.parametrize("lane", LANES)
def test_rt_13_two_records_that_are_no_objects_leave_the_lane_shown(live, lane):
    _s, mid, _key = _game(live, lane, lo_payload="7", hi_payload='"words"')
    view, g, recs = _view(live, mid, lane)
    assert view["records_unreadable"] == 2 and len(g["records"]) == 2
    assert (recs[live.ids["slo"]]["record"], recs[live.ids["shi"]]["record"]) == (7, "words")


@pytest.mark.parametrize("lane,fields", [("identity_clock", {"pt_s": 5}),
                                         ("card", {"cards": 1, "held0": 1, "ph": 1, "hd": 1, "ap": 1})],
                         ids=["identity_clock", "card"])
def test_rt_13_a_wrong_type_inside_a_record_costs_that_record_alone(live, lane, fields):
    # rw SV5: a whole record with these fields of the wrong type (an integer where the layout holds a list
    # or an object), so the fault is inside the record, not a missing key
    assert set(fields) <= set(FULL[lane]), sorted(set(fields) - set(FULL[lane]))
    wrong = whole(lane, **fields)
    _s, mid, _key = _game(live, lane, hi_payload=wrong)
    view, _g, recs = _view(live, mid, lane)
    assert recs[live.ids["shi"]]["record"] == json.loads(wrong)
    assert recs[live.ids["shi"]]["record_unreadable"] is True
    assert "record_unreadable" not in recs[live.ids["slo"]] and view["records_unreadable"] == 1


def test_rt_13_ru_3_the_record_outside_its_field_check_alone_is_left_out_of_the_comparison(live):
    # ru U3: each record is read alone against its lane's field checks (cp_record_fault): the one whose
    # `drift` is a number is unreadable, its partner's healthy record stays in the comparison
    _s, mid, _key = _game(live, "seat", hi_payload=whole("seat", drift=7))
    view, g, recs = _view(live, mid, "seat")
    assert [recs[live.ids[x]]["record"] for x in ("slo", "shi")] == [FULL["seat"], dict(FULL["seat"], drift=7)]
    assert recs[live.ids["shi"]]["record_unreadable"] is True and "record_unreadable" not in recs[live.ids["slo"]]
    assert view["records_unreadable"] == 1 and g["comparison"]["records"] == 1, (view["records_unreadable"],
                                                                                 g["comparison"])


def test_rt_13_a_wrong_record_of_another_pair_under_the_key_costs_this_game_nothing(live):
    s, mid, key = _game(live, "seat")
    c, d = live.ids["c"], live.ids["d"]
    _rec(s, "seat", key, "rtsv_elsewhere", c, d, '{"drift": [1]}')
    _rec(s, "seat", key, "rtsv_elsewhere", d, c, '{"drift": 7}')
    view, g, _recs = _view(live, mid, "seat")
    assert view["records_unreadable"] == 0 and g["comparison"]["records"] == 2
    assert all("record_unreadable" not in r for r in g["records"])


def test_rt_13_the_seat_records_wrong_type_does_not_end_the_identity_lane(live):
    s, mid, key = _game(live, "identity_clock")
    room = s._do("SELECT photon_room_id FROM matches", {})
    _rec(s, "seat", key, room, s.hi, s.lo, '"words"')            # the build the other seat relayed is read from it
    view, _g, recs = _view(live, mid, "identity_clock")
    assert len(recs) == 2 and view["records_unreadable"] == 0


# -- T14: a stored string is decoded once ------------------------------------------------------------------------

@pytest.mark.parametrize("stored", ['"null"', '"{\\"a\\": 1}"', '"words"', "null", '{"a": 1}'])
def test_rt_14_the_combat_record_faults_are_the_stored_value(live, stored):
    s, mid, _key = _game(live, "combat")
    s._do("UPDATE combat_games SET record_faults = CAST(:f AS jsonb)", {"f": stored})
    _view_, g, _recs = _view(live, mid, "combat")
    assert g["record_faults"] == json.loads(stored) and type(g["record_faults"]) is type(json.loads(stored))
