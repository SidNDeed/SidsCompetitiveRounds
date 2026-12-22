"""Round rw, lane SV5: the pairing class (W24-W28, V3, V6) by ONE rule.

Each record type has ONE shape check for a stored record (seat_evidence.record_fault,
identity_clock_evidence.ice_record_fault, card_evidence.card_record_fault,
combat_evidence.combat_record_fault); the lane's admin view and the cheat page's full view ask the
same one (a pass asks none: intake stores no other shape). The admin views run here over a stand-in session that answers each statement with
made-up rows (no database). Steam ids and every value are synthetic.
"""
import copy
import json
import os
import re
import sys
from datetime import datetime, timezone

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp  # noqa: E402
import card_evidence as ce  # noqa: E402
import card_revision_kit as ck  # noqa: E402
import combat_evidence as cbe  # noqa: E402
import combat_evidence_fixtures as cbf  # noqa: E402
import identity_clock_evidence as ice  # noqa: E402
import identity_clock_fixtures as icf  # noqa: E402
import review_measures as rm  # noqa: E402
import seat_evidence as se  # noqa: E402
import seat_evidence_fixtures as fx  # noqa: E402

API = os.path.normpath(os.path.join(HERE, "..", "api"))
NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


def _sorted_keys(v):
    """`v` as jsonb would store it: every object's keys in another order (sorted)."""
    if isinstance(v, dict):
        return {k: _sorted_keys(v[k]) for k in sorted(v)}
    if isinstance(v, list):
        return [_sorted_keys(x) for x in v]
    return v


class _Res:
    def __init__(self, rows):
        self.rows = list(rows)

    def mappings(self):
        return self

    def all(self):
        return self.rows

    def first(self):
        return self.rows[0] if self.rows else None

    def scalar(self):
        return None if not self.rows else (list(self.rows[0].values())[0] if isinstance(self.rows[0], dict)
                                           else self.rows[0][0])


class _FakeDb:
    """Answers each statement with the rows of the first (substring, rows) pair its text holds."""

    def __init__(self, table):
        self.table = table

    async def execute(self, clause, params=None):
        sql = getattr(clause, "text", str(clause))
        for sub, rows in self.table:
            if sub in sql:
                return _Res(rows)
        raise AssertionError("no stand-in rows for: " + sql[:120])


def _run(coro):
    import asyncio
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


# -- one shape check per record type ---------------------------------------------------------------------------

def _lanes():
    seat = fx.base_record()
    ident = icf.base_record()
    card = ck.fixture_record("full_game")
    combat = cbf.empty_record()
    return [("seat", se.record_fault, seat, se.LIST_ORDER, "drift", []),
            ("identity_clock", ice.ice_record_fault, ident, ice.ICE_PURGED_LISTS, "pt_s", [7]),
            ("card", ce.card_record_fault, card, ce.LIST_KEYS, "hd", [7]),
            ("combat", cbe.combat_record_fault, combat, cbe.PURGED_LISTS, "caps", "x")]


@pytest.mark.parametrize("i", range(4), ids=["seat", "identity", "card", "combat"])
def test_rw_pairing_each_type_has_one_shape_check_over_the_stored_record(i):
    lane, fault, rec, purged, field, bad = _lanes()[i]
    assert fault(rec) is None, (lane, fault(rec))                      # control: an intake-valid record
    assert fault(_sorted_keys(rec)) is None                            # jsonb's key order is no fault
    gone = {k: v for k, v in rec.items() if k not in purged}
    assert fault(gone) is None                                         # purged whole: readable
    some = dict(rec)
    some.pop(purged[0])
    assert fault(some) == purged[0]                                    # purged in part: a fault
    assert fault(dict(rec, **{field: bad})) == field                   # a value outside its check
    assert fault(dict(rec, made_up_key=1)) == "made_up_key"            # a key of no layout
    assert fault(7) == "record" and fault(None) == "record"
    assert cp.cp_record_fault(lane, dict(rec, **{field: bad})) == field  # the cheat page asks the same check


def test_rw_v3_a_seat_record_lacking_only_blk_faults_is_set_aside_and_its_partner_compares():
    good = fx.base_record()
    bad = {k: v for k, v in fx.base_record().items() if k != "blk_faults"}
    assert cp.cp_record_fault("seat", good) is None
    assert cp.cp_record_fault("seat", bad) == "blk_faults"
    assert not se.view_readable(bad) and se.view_readable(good)         # the seat view asks the same check
    recs = [{"seat": 1, "other": 2, "rec": good, "header_version": "1.41.0", "conflict": False}]
    assert rm.game_view(recs, None, set(), None)["aggregates"]          # the partner alone still compares


def test_rw_w27_drift_empty_is_unreadable_to_the_view():
    assert se.view_readable(fx.base_record())
    assert not se.view_readable(fx.base_record(drift=[]))


# -- the admin views over a stand-in session -------------------------------------------------------------------

def _seat_row(i, seat, other, rec, room="rv_room_r8"):
    return {"id": i, "attach_key": room, "seat_player_id": seat, "other_player_id": other,
            "seat_steam": "1000000000000%03d" % seat, "other_steam": "1000000000000%03d" % other,
            "payload_text": json.dumps(rec), "header_mod_version": "1.41.0", "conflict_at": None,
            "conflict_kind": None, "received_at": NOW, "lists_purged_at": None, "payload_bytes": 100}


def test_rw_w27_the_seat_view_marks_drift_empty_and_compares_the_partner():
    rows = [_seat_row(1, 11, 12, fx.base_record(drift=[])), _seat_row(2, 12, 11, fx.base_record())]
    db = _FakeDb([("FROM seat_evidence_games", []), ("FROM mod_release_digests", []),
                  ("FROM seat_evidence e JOIN players", rows), ("FROM seat_evidence_findings", []),
                  ("FROM client_compat_events", [])])
    out = _run(se.admin_view(db, stable_game_key="rv_stable"))
    g = out["games"][0]
    assert g["records"][0].get("record_unreadable") is True and "record_unreadable" not in g["records"][1]
    aggs = g["comparison"]["aggregates"]
    assert aggs[0] is None and aggs[1] is not None, aggs


def _ice_row(i, seat, other, rec, room="rv_room_r8"):
    return {"id": i, "seat_player_id": seat, "other_player_id": other, "seat_steam": "1000000000000%03d" % seat,
            "other_steam": "1000000000000%03d" % other, "attach_key": room, "payload_text": json.dumps(rec),
            "header_mod_version": "1.41.0", "conflict_at": None, "conflict_kind": None, "conn_class": None,
            "conn_ranges": None, "post_clock": None, "post_proc": None, "received_at": NOW,
            "lists_purged_at": None, "payload_bytes": 100}


def test_rw_w28_the_identity_view_marks_pt_s_7_and_keeps_the_partners_fit():
    rows = [_ice_row(1, 11, 12, icf.base_record(pt_s=[7])),
            _ice_row(2, 12, 11, icf.base_record(proc=icf.PROC_B))]
    db = _FakeDb([("FROM identity_clock_games", []), ("FROM mod_release_digests", []),
                  ("FROM game_file_digests", []), ("FROM identity_clock_evidence e JOIN players", rows),
                  ("FROM seat_evidence WHERE", []), ("FROM seat_evidence_findings", [])])
    out = _run(ice.ice_admin_view(db, stable_game_key="rv_stable"))
    g = out["games"][0]
    assert g["records"][0].get("record_unreadable") is True and "record_unreadable" not in g["records"][1]
    assert [f["seat_index"] for f in g["fits"]] == [1], g["fits"]


def test_rw_w24_the_relayed_build_is_the_partners_own_record_for_this_pair():
    row = _ice_row(1, 11, 12, icf.base_record())
    mine = {"build_version": "1.41.0", "build_variant": "", "build_commit": "", "dll_sha256": ""}
    seat_rows = [dict(mine, seat_player_id=11, other_player_id=12, attach_key=row["attach_key"],
                      payload_text=json.dumps(fx.base_record(other_build="made-up-for-11"))),
                 dict(mine, seat_player_id=12, other_player_id=11, attach_key=row["attach_key"],
                      payload_text=json.dumps(fx.base_record(other_build="relayed-for-11"))),
                 dict(mine, seat_player_id=12, other_player_id=13, attach_key=row["attach_key"],
                      payload_text=json.dumps(fx.base_record(other_build="relayed-for-13")))]
    db = _FakeDb([("FROM seat_evidence WHERE", seat_rows)])
    views = _run(ice.ice_views_shown(db, "rv_stable", [row]))
    assert views[0]["relayed_build"] == "relayed-for-11", views[0]["relayed_build"]
    # control: with the third account's record absent the answer is the same
    db2 = _FakeDb([("FROM seat_evidence WHERE", seat_rows[:2])])
    assert _run(ice.ice_views_shown(db2, "rv_stable", [row]))[0]["relayed_build"] == "relayed-for-11"


def _card_row(i, seat, other, rec, room="rv_room_r8"):
    return {"id": i, "attach_key": room, "seat_player_id": seat, "other_player_id": other,
            "seat_steam": "1000000000000%03d" % seat, "other_steam": "1000000000000%03d" % other,
            "payload": rec, "pool_digest": None, "pool_state": None, "deal_profile": None, "conflict_at": None,
            "conflict_kind": None, "received_at": NOW, "lists_purged_at": None, "payload_bytes": 100}


def test_rw_w25_w26_the_card_view_names_each_row_by_its_listed_record():
    full = ck.fixture_record("full_game")
    purged = {k: v for k, v in full.items() if k not in ce.LIST_KEYS}
    rows = [_card_row(1, 11, 12, purged), _card_row(2, 12, 11, full)]
    db = _FakeDb([("FROM card_games", []), ("count(*) FROM card_evidence", []),
                  ("FROM card_evidence e JOIN players", rows), ("card_hand_outside", []),
                  ("card_phase_outside", []), ("FROM card_contrib", []), ("FROM seat_evidence_findings", [])])
    g = _run(ce.admin_view(db, stable_game_key="rv_stable"))["games"][0]
    m = g["measures"]
    assert m["records"] and [r["b4.rec.index"] for r in m["records"]] == [1], m["records"]
    assert m["hands"] and {r["b4.hand.recorder"] for r in m["hands"]} == {1}
    assert all(r["b4.ph.recorder"] == 1 for r in m["phases"])
    assert g["compared_records"] == [1]


@pytest.mark.parametrize("other_room, records, compared", [("rv_room_r9", 1, [1]), ("rv_room_r8", 2, None)],
                         ids=["two-rooms", "one-room-control"])
def test_the_card_view_compares_the_records_of_one_room(other_room, records, compared):
    """No match is attached. Two rooms can be two games: both records are listed, the newer one alone is compared."""
    full = ck.fixture_record("full_game")
    rows = [_card_row(1, 11, 12, full), _card_row(2, 12, 11, ck.mirror(full), room=other_room)]
    db = _FakeDb([("FROM card_games", []), ("count(*) FROM card_evidence", []),
                  ("FROM card_evidence e JOIN players", rows), ("card_hand_outside", []),
                  ("card_phase_outside", []), ("FROM card_contrib", []), ("FROM seat_evidence_findings", [])])
    g = _run(ce.admin_view(db, stable_game_key="rv_stable"))["games"][0]
    game = g["measures"]["game"]
    assert len(g["records"]) == 2
    assert (game["b4.game.records"], game["b4.game.paired"]) == (records, int(records == 2))
    assert g.get("compared_records") == compared


@pytest.mark.parametrize("lane, view", [("seat", se.admin_view), ("card", ce.admin_view)], ids=["seat", "card"])
def test_a_game_row_with_no_record_left_answers_no_game(lane, view):
    """The game's row stands with no match, and no record does: both views answer an empty list of games."""
    game = {"stable_game_key": "rv_stable", "pair_lo": 11, "pair_hi": 12, "match_id": None, "series_sc": None,
            "finalized_at": None, "evaluated_rev": None, "derive_fault": None}
    table = {"seat": "seat_evidence_games", "card": "card_games"}[lane]
    db = _FakeDb([("FROM " + table, [game]), ("FROM mod_release_digests", []), ("count(*) FROM card_evidence", []),
                  ("FROM %s_evidence e JOIN players" % lane, [])])
    assert _run(view(db, stable_game_key="rv_stable"))["games"] == []


def test_rw_w26_card_positions_move_every_record_index_field():
    entry = {"records": [{}, {}], "measures": {"records": [{"b4.rec.index": 0}], "hands": [{"b4.hand.recorder": 0}],
                                               "phases": [{"b4.ph.recorder": 0}]}}
    got = se.card_record_positions(entry, [1])["measures"]
    assert got == {"records": [{"b4.rec.index": 1}], "hands": [{"b4.hand.recorder": 1}],
                   "phases": [{"b4.ph.recorder": 1}]}


def test_rw_w26_the_card_position_fields_are_every_field_card_view_fills_with_rf_i():
    with open(os.path.join(API, "card_measures.py"), encoding="utf-8") as f:
        src = f.read()
    filled = set(re.findall(r'"(b4\.[a-z]+\.[a-z_]+)": rf\.i\b', src))
    assert filled == {"b4.hand.recorder", "b4.ph.recorder", "b4.rec.index"}
    assert {field for _rows, field in se.CARD_POSITION_FIELDS} == filled


# -- V6: the full view cuts a game's records with every position --------------------------------------------------

def test_rw_v6_the_full_view_moves_positions_when_it_cuts_another_rooms_record():
    room, steams = "rv_room_r8", {"1000000000000011", "1000000000000012"}
    a = {"attach_key": "rv_other_room_r8", "seat_steam_id": "1000000000000011", "other_steam_id": "1000000000000012"}
    b = {"attach_key": room, "seat_steam_id": "1000000000000012", "other_steam_id": "1000000000000011"}
    view = {"games": [{"match_id": "m1", "stable_game_key": "k", "records": [a, b], "findings": [],
                       "comparison": {"aggregates": [None, {"n": 4}], "case_table": [{"victim_index": 1}]}}]}
    g = cp.game_only_view(view, "m1", room, steams, lane="seat", pair=("p1", "p2"), finding_keys=())["games"][0]
    assert g["records"] == [b]
    assert g["comparison"]["aggregates"] == [{"n": 4}] and g["comparison"]["case_table"] == [{"victim_index": 0}]
    ident = {"games": [{"match_id": "m1", "stable_game_key": "k", "records": [a, b], "findings": [],
                        "fits": [{"seat_index": 1}], "points": [{"seat": 1}, {"seat": 0}]}]}
    gi = cp.game_only_view(ident, "m1", room, steams, lane="identity_clock", pair=("p1", "p2"),
                           finding_keys=())["games"][0]
    assert gi["fits"] == [{"seat_index": 0}] and gi["points"] == [{"seat": 0}, {"seat": None}]
    # control: nothing cut, nothing moved
    same = {"games": [{"match_id": "m1", "stable_game_key": "k", "records": [b], "findings": [],
                       "comparison": {"aggregates": [{"n": 4}], "case_table": [{"victim_index": 0}]}}]}
    g2 = cp.game_only_view(same, "m1", room, steams, lane="seat", pair=("p1", "p2"), finding_keys=())["games"][0]
    assert g2["comparison"]["case_table"] == [{"victim_index": 0}]
