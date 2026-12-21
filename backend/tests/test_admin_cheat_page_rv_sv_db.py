"""Round rv, lane SV4 against a real PostgreSQL 16: the stored JSON ruling
(every writer stores an object; a stored value that is not one is unreadable
and marks only its own record in a view or its own game in a pass, never
another game's finding, never a posted flag), and every per-record position
of a view naming the record it came from. The set-up is round rt's
(test_admin_cheat_page_rt_sv_g_db.py). Each test named test_rv_<n>_... is the
proof of finding V<n> (line n + 1 of codex-rv/rv.out). Payloads are MADE UP;
steam ids are synthetic."""
import json
import os
import sys
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import card_evidence as ce  # noqa: E402
import combat_evidence as cbe  # noqa: E402
import identity_clock_evidence as ice  # noqa: E402
import seat_evidence as se  # noqa: E402
from test_admin_cheat_page_r2_G_db import REV  # noqa: E402
from test_admin_cheat_page_rt_sv_g_db import (  # noqa: E402,F401
    BIG, FINE, FULL, _find, _game, _rec, _view, live, seat_aggregate, whole)

# rw SV5: ONE stored shape check per record type reads the whole record; the readable records below are
# whole fixture records (FINE, FULL), the faulty ones stay as they were

SEAT_STRING = '"{\\"drift\\": [1, 0, 0], \\"other_build\\": \\"made-up\\"}"'   # a JSON string, as stored
NOT_OBJECTS = [SEAT_STRING, "[]", "7", '{"drift": [1, 0, 0], "big": %s}' % BIG]
NOT_OBJECT_IDS = ["string", "empty-list", "number", "undecodable"]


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


def _flag_rule(rid):
    rule = types.SimpleNamespace(id=rid, effect="flag", post=True, post_since=None)
    return types.SimpleNamespace(rev=REV, rule=lambda _i: rule, render_line=lambda r, items: "made-up line")


def _seat_finding(s, mid, key, rid, details):
    return int(s._do(
        "INSERT INTO seat_evidence_findings (scope, domain, dedup_key, rule_id, rules_rev, match_id, details, "
        " computed_at, changed_at) VALUES ('game', 'seat', :dk, :r, :rev, :m, CAST(:d AS jsonb), :t, :t) "
        "RETURNING id", {"dk": "%s|%s|%s" % (key, s.lo, s.hi), "r": rid, "rev": REV, "m": mid, "d": details,
                         "t": s.now}))


# -- V24, V25: a stored details value that is no object is never posted, and never empties a posted flag ---------

@pytest.mark.parametrize("details", ['"{\\"items\\": [{\\"ms\\": 4}]}"', "7", "[]", '{"items": [{"ms": %s}]}' % BIG],
                         ids=["string", "number", "list", "undecodable"])
def test_rv_24_25_an_unreadable_detail_posts_nothing_and_keeps_a_posted_flag(live, details):
    s, mid, key = _game(live, "seat")
    fid = _seat_finding(s, mid, key, "r0rvsv01", '{"items": [{"ms": 4}]}')
    assert _db(live, lambda db: se.post_finding(db, fid, _flag_rule("r0rvsv01"))) == "posted"
    before = s._do("SELECT CAST(flag_details AS text) FROM flagged_matches", {})
    assert json.loads(before)["items"] == [{"ms": 4}]
    s._do("UPDATE seat_evidence_findings SET details = CAST(:d AS jsonb) WHERE id = :i", {"d": details, "i": fid})
    assert _db(live, lambda db: se.post_finding(db, fid, _flag_rule("r0rvsv01"))) == "unreadable"
    assert s._do("SELECT CAST(flag_details AS text) FROM flagged_matches", {}) == before


@pytest.mark.parametrize("details", ['"{\\"items\\": [{\\"ms\\": 4}]}"', "7"], ids=["string", "number"])
def test_rv_25_an_unreadable_detail_of_an_unposted_finding_inserts_no_flag(live, details):
    s, mid, key = _game(live, "seat")
    n0 = int(s._do("SELECT count(*) FROM flagged_matches", {}))
    fid = _seat_finding(s, mid, key, "r0rvsv02", details)
    assert _db(live, lambda db: se.post_finding(db, fid, _flag_rule("r0rvsv02"))) == "unreadable"
    assert int(s._do("SELECT count(*) FROM flagged_matches", {})) == n0
    assert s._do("SELECT flag_id FROM seat_evidence_findings WHERE id = :i", {"i": fid}) is None


# -- V21, V26: a record that is no object makes its own game unreadable: marked, committed, nothing else touched --

def _seat_rs(seen):
    def evaluate_game(records, match, registry):
        seen.append(len(records))
        return [], 0, 0
    return types.SimpleNamespace(rev=REV, params=None, game_rules=[], rule=lambda _i: None,
                                 evaluate_game=evaluate_game)


@pytest.mark.parametrize("stored", NOT_OBJECTS, ids=NOT_OBJECT_IDS)
def test_rv_21_26_the_seat_pass_marks_the_game_and_keeps_its_findings(live, stored):
    s, mid, key = _game(live, "seat", hi_payload=stored)
    s._do("UPDATE seat_evidence_games SET finalized_at = NULL, evaluated_rev = NULL, processed_at = NULL", {})
    fid = _seat_finding(s, mid, key, "r0rvsv03", '{"items": [{"ms": 4}]}')
    seen = []
    got = _db(live, lambda db: se.evaluate_one(db, key, s.lo, s.hi, set(), _seat_rs(seen)))
    assert got == ("unreadable", 0, 0, False) and seen == [], got
    row = live.run(_one(live, "SELECT processed_at, evaluated_rev, finalized_at, match_id FROM seat_evidence_games"))
    assert row["processed_at"] is not None and row["evaluated_rev"] is None and row["finalized_at"] is None
    assert str(row["match_id"]) == str(mid)
    assert s._do("SELECT count(*) FROM seat_evidence_findings WHERE id = :i", {"i": fid}) == 1


WITH_LISTS = FINE["seat"]                     # a whole seat record, its five event lists present
assert all(k in FULL["seat"] for k in ("blk_sent", "hit_recv", "blk_recv", "hit_sent", "age_b"))


def test_rv_21_object_records_are_evaluated_as_before_control(live):
    s, mid, key = _game(live, "seat", lo_payload=WITH_LISTS, hi_payload=WITH_LISTS)
    s._do("UPDATE seat_evidence_games SET finalized_at = NULL, evaluated_rev = NULL", {})
    fid = _seat_finding(s, mid, key, "r0rvsv04", '{"items": [{"ms": 4}]}')
    seen = []
    got = _db(live, lambda db: se.evaluate_one(db, key, s.lo, s.hi, set(), _seat_rs(seen)))
    assert got[0] in ("final", "evaluated") and seen == [2], (got, seen)
    # the evaluation produced nothing, so the unposted finding it owned is gone: the path behind the check ran
    assert s._do("SELECT count(*) FROM seat_evidence_findings WHERE id = :i", {"i": fid}) == 0


def test_rv_26_the_unreadable_game_goes_behind_a_waiting_game(live):
    s, mid, key = _game(live, "seat", hi_payload="[]")
    s._do("UPDATE seat_evidence_games SET finalized_at = NULL, evaluated_rev = NULL, processed_at = NULL", {})
    _db(live, lambda db: se.evaluate_one(db, key, s.lo, s.hi, set(), _seat_rs([])))
    s._do("INSERT INTO seat_evidence_games (stable_game_key, pair_lo, pair_hi) VALUES ('rvsv_waiting', :lo, :hi)",
          {"lo": s.lo, "hi": s.hi})
    _rec(s, "seat", "rvsv_waiting", "rvsv_waiting_room", s.lo, s.hi, FINE["seat"])

    async def cands():
        async with live.sm() as db:
            return (await db.execute(se._CANDIDATES, {"lim": 2, "rev": REV})).all()
    got = [r[0] for r in live.run(cands())]
    assert got[0] == "rvsv_waiting" and key in got, got


async def _one(live, sql):
    from sqlalchemy import text
    async with live.sm() as db:
        return (await db.execute(text(sql))).mappings().first()


# -- V22, V23: the identity pass: its own record, or the seat record relaying its build, unreadable ---------------

def _ice_rs(seen):
    def evaluate_identity(views, regs):
        seen.append([v["relayed_build"] for v in views])
        return [], 0, 0
    return types.SimpleNamespace(rev=REV, params=None, rule=lambda _i: None, evaluate_identity=evaluate_identity)


def _ice_game(live, own=None, relay=None):
    s, mid, key = _game(live, "identity_clock", hi_payload=own)
    s._do("UPDATE identity_clock_games SET finalized_at = NULL, evaluated_rev = NULL, processed_at = NULL", {})
    room = s._do("SELECT photon_room_id FROM matches WHERE id = :m", {"m": mid})
    if relay is not None:
        _rec(s, "seat", key, room, s.lo, s.hi, relay)        # lo's seat record relays the build of hi
    return s, mid, key


@pytest.mark.parametrize("stored", NOT_OBJECTS, ids=NOT_OBJECT_IDS)
def test_rv_22_an_unreadable_identity_record_marks_its_game(live, stored):
    s, _mid, key = _ice_game(live, own=stored)
    seen = []
    got = _db(live, lambda db: ice.ice_evaluate_one(db, key, s.lo, s.hi, {}, _ice_rs(seen)))
    assert got == ("unreadable", 0, 0, False) and seen == [], got
    assert live.run(_one(live, "SELECT processed_at FROM identity_clock_games"))["processed_at"] is not None


@pytest.mark.parametrize("relay", NOT_OBJECTS, ids=NOT_OBJECT_IDS)
def test_rv_23_an_unreadable_relaying_seat_record_marks_the_game_not_no_build(live, relay):
    s, _mid, key = _ice_game(live, relay=relay)
    seen = []
    got = _db(live, lambda db: ice.ice_evaluate_one(db, key, s.lo, s.hi, {}, _ice_rs(seen)))
    assert got == ("unreadable", 0, 0, False) and seen == [], (got, seen)


def test_rv_23_a_readable_relaying_seat_record_relays_its_build_control(live):
    build = "9.9.9|STANDALONE|abcdef999999"               # a made-up build in the record's own form
    s, _mid, key = _ice_game(live, relay=whole("seat", other_build=build))
    seen = []
    got = _db(live, lambda db: ice.ice_evaluate_one(db, key, s.lo, s.hi, {}, _ice_rs(seen)))
    assert got[0] in ("final", "evaluated") and seen and build in seen[0], (got, seen)


@pytest.mark.parametrize("over", [{"drift": 7}, {"made_up": 1}], ids=["wrong-type", "extra-key"])
def test_rv_23_mr3_a_seat_record_failing_its_shape_check_relays_nothing_and_marks_the_game(live, over):
    # integrator's ruling (MR3): a seat record that fails its shape check is unreadable everywhere; the
    # identity pass never takes the relayed build from it, and the game is counted unreadable
    build = "9.9.9|STANDALONE|abcdef999999"
    relay = json.dumps(dict(FULL["seat"], other_build=build, **over))
    assert se.record_fault(json.loads(relay)) is not None                   # the input is faulty
    s, mid, key = _ice_game(live, relay=relay)
    seen = []
    got = _db(live, lambda db: ice.ice_evaluate_one(db, key, s.lo, s.hi, {}, _ice_rs(seen)))
    assert got == ("unreadable", 0, 0, False) and seen == [], (got, seen)    # nothing evaluated
    assert live.run(_one(live, "SELECT processed_at FROM identity_clock_games"))["processed_at"] is not None
    # the admin view's reading relays none from it either
    room = s._do("SELECT photon_room_id FROM matches WHERE id = :m", {"m": mid})
    rows = [{"seat_player_id": s.hi, "other_player_id": s.lo, "attach_key": room,
             "payload": FULL["identity_clock"], "header_mod_version": "1.41.0", "conflict_at": None,
        "conn_class": None, "conn_ranges": None, "post_clock": None, "post_proc": None}]
    (v,) = _db(live, lambda db: ice.ice_views(db, key, rows, relay=ice.ice_relayed_build_shown))
    assert v["relayed_build"] is None, v["relayed_build"]


def test_rv_23_no_seat_record_at_all_relays_no_build_control(live):
    s, _mid, key = _ice_game(live)
    seen = []
    got = _db(live, lambda db: ice.ice_evaluate_one(db, key, s.lo, s.hi, {}, _ice_rs(seen)))
    assert got[0] in ("final", "evaluated") and seen == [[None, None]], (got, seen)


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
