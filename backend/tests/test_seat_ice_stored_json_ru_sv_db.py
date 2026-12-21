"""Round ru, lane SV3, the U35 class in seat_evidence.py and
identity_clock_evidence.py against a real PostgreSQL 16: every stored JSON
value is decoded once (a stored JSON string stays that string), and one that
cannot be decoded marks only its own record (an admin view) or its own game (a
pass). The set-up is round rt's (test_admin_cheat_page_rt_sv_g_db.py).
Payloads are MADE UP; steam ids are synthetic."""
import os
import sys
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import identity_clock_evidence as ice  # noqa: E402
import seat_evidence as se  # noqa: E402
from test_admin_cheat_page_r2_G_db import REV  # noqa: E402
from test_admin_cheat_page_rt_sv_g_db import BIG, FINE, FULL, _game, _rec, live  # noqa: E402,F401  (live: the fixture)

SEAT_STRING = '"{\\"drift\\": [1, 0, 0], \\"other_build\\": \\"made-up\\"}"'   # a JSON string, as stored


def _db(live, fn):
    async def go():
        async with live.sm() as db:
            return await fn(db)
    return live.run(go())


def _by_seat(live, game):
    return {r["seat_steam_id"]: r for r in game["records"]}


@pytest.fixture(autouse=True)
def _limit():
    old = sys.get_int_max_str_digits()
    sys.set_int_max_str_digits(4300)                 # the process default the server runs with
    yield
    sys.set_int_max_str_digits(old)


# -- admin views: a stored string stays a string; an undecodable record is marked alone ----------------------

@pytest.mark.parametrize("lane", ["seat", "identity_clock"])
def test_ru_35s_a_stored_json_string_record_is_shown_as_that_string(live, lane):
    _s, _mid, key = _game(live, lane, hi_payload=SEAT_STRING)
    view = se.admin_view if lane == "seat" else ice.ice_admin_view
    (g,) = _db(live, lambda db: view(db, stable_game_key=key))["games"]
    recs = _by_seat(live, g)
    assert recs[live.ids["shi"]]["record"] == '{"drift": [1, 0, 0], "other_build": "made-up"}', recs
    # rv (stored JSON ruling): a stored value that is no object is unreadable, and marked so
    assert recs[live.ids["shi"]]["record_unreadable"] is True


@pytest.mark.parametrize("lane", ["seat", "identity_clock"])
def test_ru_35s_an_undecodable_record_is_marked_and_its_partner_shown(live, lane):
    _s, _mid, key = _game(live, lane, hi_payload=FINE[lane][:-1] + ', "big": %s}' % BIG)
    view = se.admin_view if lane == "seat" else ice.ice_admin_view
    (g,) = _db(live, lambda db: view(db, stable_game_key=key))["games"]
    recs = _by_seat(live, g)
    assert recs[live.ids["shi"]]["record"] is None and recs[live.ids["shi"]]["record_unreadable"] is True
    assert recs[live.ids["slo"]]["record"] == __import__("json").loads(FINE[lane])
    assert "record_unreadable" not in recs[live.ids["slo"]] and len(g["compared_records"]) == 1


@pytest.mark.parametrize("lane", ["seat", "identity_clock"])
def test_ru_35s_finding_details_stored_as_a_string_stay_that_string(live, lane):
    s, mid, key = _game(live, lane)
    dedup = ("%s|%s|%s" % (key, s.lo, s.hi)) if lane == "seat" else ice.ice_dedup_key(key, s.lo, s.hi)
    s._do("INSERT INTO seat_evidence_findings (scope, domain, dedup_key, rule_id, rules_rev, match_id, details, "
          " computed_at, changed_at) VALUES ('game', 'seat', :dk, 'r0rusv01', :rev, :m, CAST(:d AS jsonb), :t, :t)",
          {"dk": dedup, "rev": REV, "m": mid, "d": '"{\\"items\\": [1]}"', "t": s.now})
    view = se.admin_view if lane == "seat" else ice.ice_admin_view
    (g,) = _db(live, lambda db: view(db, stable_game_key=key))["games"]
    assert [f["details"] for f in g["findings"]] == ['{"items": [1]}'], g["findings"]


def test_ru_35s_an_object_record_is_shown_as_stored_control(live):
    _s, _mid, key = _game(live, "seat")
    (g,) = _db(live, lambda db: se.admin_view(db, stable_game_key=key))["games"]
    # rw SV5: the record is a whole fixture record (the one stored shape check reads every key)
    assert len(g["records"]) == 2 and all(r["record"] == FULL["seat"] for r in g["records"])
    assert all("record_unreadable" not in r for r in g["records"]) and "compared_records" not in g


# -- ice_views: the seat record's relayed build is read from an object only --------------------------------------

def _ident_rows(s):
    return [{"seat_player_id": s.hi, "other_player_id": s.lo, "attach_key": None, "payload": {},
             "header_mod_version": "1.41.0", "conflict_at": None, "conn_class": None, "conn_ranges": None,
             "post_clock": None, "post_proc": None}]


@pytest.mark.parametrize("stored,want", [(SEAT_STRING, None),
                                         ('{"other_build": "made-up", "big": %s}' % BIG, None),
                                         # MR3 ruling: only a seat record that passes its shape check relays
                                         (__import__("json").dumps(dict(FULL["seat"], other_build="made-up")),
                                          "made-up")],
                         ids=["string", "undecodable", "object-control"])
def test_ru_35s_the_relayed_build_comes_from_a_seat_record_object_only(live, stored, want):
    s, _mid, key = _game(live, "identity_clock")
    room = s._do("SELECT photon_room_id FROM matches", {})
    _rec(s, "seat", key, room, s.lo, s.hi, stored)          # lo's seat record relays the build of hi
    rows = _ident_rows(s)
    rows[0]["attach_key"] = room
    # rv: the admin view's reading (an unreadable seat record relays none); the pass's reading raises, below
    (v,) = _db(live, lambda db: ice.ice_views(db, key, rows, relay=ice.ice_relayed_build_shown))
    assert v["relayed_build"] == want, v["relayed_build"]
    if want is None:
        with pytest.raises(se.StoredJsonUnreadable):
            _db(live, lambda db: ice.ice_views(db, key, rows))
    else:
        (v,) = _db(live, lambda db: ice.ice_views(db, key, rows))
        assert v["relayed_build"] == want


# -- the passes: a record that is no object, or cannot be decoded, is that game's error --------------------------

@pytest.mark.parametrize("stored", [SEAT_STRING, '{"drift": [1, 0, 0], "big": %s}' % BIG],
                         ids=["string", "undecodable"])
def test_ru_35s_the_seat_pass_reads_no_string_as_a_record(live, stored):
    s, mid, key = _game(live, "seat", hi_payload=stored)
    s._do("UPDATE seat_evidence_games SET finalized_at = NULL, evaluated_rev = NULL", {})
    rs = types.SimpleNamespace(rev=REV, params=None, game_rules=[], rule=lambda _i: None)

    async def go(db):
        return await se.evaluate_one(db, key, s.lo, s.hi, set(), rs)
    # rv (stored JSON ruling): the game is marked unreadable, nothing is evaluated (rs has no evaluate_game)
    assert _db(live, go) == ("unreadable", 0, 0, False)


def test_ru_35s_a_posted_findings_details_string_posts_nothing(live):
    s, mid, key = _game(live, "seat")
    fid = int(s._do(
        "INSERT INTO seat_evidence_findings (scope, domain, dedup_key, rule_id, rules_rev, match_id, details, "
        " computed_at, changed_at) VALUES ('game', 'seat', :dk, 'r0rusv02', :rev, :m, CAST(:d AS jsonb), :t, :t) "
        "RETURNING id", {"dk": "%s|%s|%s" % (key, s.lo, s.hi), "rev": REV, "m": mid,
                         "d": '"{\\"items\\": [{\\"ms\\": 4}]}"', "t": s.now}))
    rule = types.SimpleNamespace(id="r0rusv02", effect="flag", post=True, post_since=None)
    rs = types.SimpleNamespace(rev=REV, rule=lambda _i: rule, render_line=lambda r, items: "made-up line")

    async def go(db):
        got = await se.post_finding(db, fid, rs)
        await db.commit()
        return got
    # rv (stored JSON ruling): a details value that is no object is unreadable and is never posted
    assert _db(live, go) == "unreadable"
    assert s._do("SELECT count(*) FROM flagged_matches", {}) == 0


def test_ru_35s_stored_json_decodes_text_once_and_never_a_decoded_value():
    assert se.stored_json({"payload_text": '"{}"'}, "payload") == "{}"
    assert se.stored_json({"payload": "{}"}, "payload") == "{}"              # a reader's decoded string stays
    assert se.stored_json({"payload_text": None}, "payload") is None
    with pytest.raises(se.StoredJsonUnreadable):
        se.stored_record({"payload_text": '"{}"'})
    assert se.stored_record({"payload_text": '{"a": 1}'}) == {"a": 1}
