"""Lane rm-Y3, the PostgreSQL twin of test_admin_cheat_page_rm_y3.py: the
full game view and the game's record columns over the real lane views and
statements (R12, R13, R26, R28, R37 of codex-rm/RM-JUDGED.md).

Reuses lane G's live fixture and seeding (test_admin_cheat_page_r2_G_db).
Rules, players and keys are MADE UP."""
import json
from datetime import timedelta

from test_admin_cheat_page_r2_G_db import (R_ONE, R_TWO, REV, Seed, _col, _get, _view_rules,  # noqa: F401
                                           live)

OBJ = {"items": [{"ms": 0}]}


def _stored(s, scope, rule, mid, dedup, details_json):
    """One seat_evidence_findings row; `details_json` is the jsonb value's own JSON text."""
    return int(s._do(
        "INSERT INTO seat_evidence_findings (scope, domain, dedup_key, rule_id, rules_rev, match_id, "
        " details, computed_at, changed_at) "
        "VALUES (:sc, 'seat', :dk, :r, :rev, :m, CAST(:d AS jsonb), :t, :t) RETURNING id",
        {"sc": scope, "dk": dedup, "r": rule, "rev": REV, "m": mid, "d": details_json, "t": s.now}))


def _seat_findings(body):
    return {f["rule_id"]: f for g in body["views"]["seat"]["games"] for f in g["findings"]}


# -- R12 ------------------------------------------------------------

def test_rm_y3_r12_db_a_sitting_row_sharing_key_and_rule_admits_no_other_games_finding(live):
    s = Seed(live)
    room_a, room_b = s.room(), s.room()
    a = s.match(room=room_a, ended=s.now - timedelta(hours=3))
    b = s.match(room=room_b, ended=s.now - timedelta(hours=2))
    key = "rmy3r12key"
    s.rec("seat", key, room_b, s.lo, s.hi)
    s.game("seat", key, b)
    dedup = "%s|%s|%s" % (key, s.lo, s.hi)
    s.finding(R_ONE, a, dedup, flag=s.flag(a))                 # A's retained game row
    _stored(s, "sitting", R_ONE, b, dedup, json.dumps(OBJ))    # B's sitting row: same key and rule id
    body = _get(live, "game", match_id=b, full="1")
    assert body["findings_total"] == 1                         # baseline: B lists its sitting row
    assert _view_rules(body["views"], []) == [], _view_rules(body["views"], [])
    # control: B's own game row under the key is shown
    s.finding(R_TWO, b, dedup)
    body = _get(live, "game", match_id=b, full="1")
    assert _view_rules(body["views"], []) == [R_TWO], _view_rules(body["views"], [])


# -- R13 ------------------------------------------------------------

def test_rm_y3_r13_db_an_older_readable_sitting_row_lends_no_id_to_an_unreadable_game_finding(live):
    s = Seed(live)
    room = s.room()
    b = s.match(room=room)
    key = "rmy3r13key"
    s.rec("seat", key, room, s.lo, s.hi)
    s.game("seat", key, b)
    dedup = "%s|%s|%s" % (key, s.lo, s.hi)
    older = _stored(s, "sitting", R_ONE, b, dedup, json.dumps(OBJ))
    game = _stored(s, "game", R_ONE, b, dedup, json.dumps(json.dumps(OBJ)))   # a jsonb STRING of object text
    assert older < game
    body = _get(live, "game", match_id=b, full="1")
    listed = {it["id"]: it for it in body["both"] + [x for c in body["columns"] for x in c["findings"]]}
    assert listed[game]["unreadable"] is True                  # baseline: the page reads the game row unreadable
    shown = _seat_findings(body)
    assert shown[R_ONE]["details"] is None and shown[R_ONE]["unreadable"] is True, shown


# -- R26 ------------------------------------------------------------

def test_rm_y3_r26_db_every_key_over_the_pair_cap_keeps_review_rules(live):
    s = Seed(live)
    room = s.room()
    mid = s.match(room=room)
    key = "rmy3r26shared"
    s.rec("seat", key, room, s.lo, s.hi)
    c, d, e = live.ids["c"], live.ids["d"], live.ids["e"]
    for seat, other in ((c, d), (d, e), (e, c)):              # three more pairs under the same key
        s.rec("seat", key, "rmy3_elsewhere", seat, other)
    s.game("seat", key, mid)
    seat_view = _get(live, "game", match_id=mid, full="1")["views"]["seat"]
    assert (seat_view.get("keys_total"), seat_view.get("keys_cut"), seat_view.get("games")) == (1, True, []), \
        seat_view
    assert seat_view.get("review_rules") == REV, seat_view
    # control: a followed key carries it as before
    room2 = s.room()
    mid2 = s.match(room=room2)
    s.rec("seat", "rmy3r26alone", room2, s.lo, s.hi)
    s.game("seat", "rmy3r26alone", mid2)
    seat2 = _get(live, "game", match_id=mid2, full="1")["views"]["seat"]
    assert seat2.get("review_rules") == REV and seat2.get("keys_cut") is False, seat2


# -- R28 ------------------------------------------------------------

def test_rm_y3_r28_db_a_stored_string_of_ordinary_text_leaves_the_lane_shown(live):
    s = Seed(live)
    room = s.room()
    b = s.match(room=room)
    key = "rmy3r28key"
    s.rec("seat", key, room, s.lo, s.hi)
    s.game("seat", key, b)
    dedup = "%s|%s|%s" % (key, s.lo, s.hi)
    bad = _stored(s, "game", R_ONE, b, dedup, json.dumps("plain made-up words"))
    ok = _stored(s, "game", R_TWO, b, dedup, json.dumps(OBJ))
    body = _get(live, "game", match_id=b, full="1")
    assert "error" not in body["views"]["seat"], body["views"]["seat"]
    listed = {it["id"]: it for it in body["both"] + [x for c in body["columns"] for x in c["findings"]]}
    assert (listed[bad]["unreadable"], listed[ok]["unreadable"]) == (True, False)
    shown = _seat_findings(body)
    assert shown[R_TWO]["details"] == OBJ and "unreadable" not in shown[R_TWO], shown
    assert shown[R_ONE]["details"] is None and shown[R_ONE]["unreadable"] is True, shown


# -- R37 ------------------------------------------------------------

def test_rm_y3_r37_db_records_with_one_receipt_time_show_the_newest_by_id(live):
    s = Seed(live)
    room = s.room()
    mid = s.match(room=room)
    for i, ver in enumerate(("1.41.0", "1.41.1", "1.41.2")):  # one receipt time, ascending ids
        key = "rmy3r37key%d" % i                              # one record per seat and key: a key each
        s.game("seat", key, mid)
        p = json.dumps({"made_up": key})
        s._do("INSERT INTO seat_evidence (stable_game_key, attach_key, seat_player_id, other_player_id, "
              " header_mod_version, payload, payload_sha256, received_at) "
              "VALUES (:k, :r, :s, :o, :v, CAST(:p AS jsonb), :h, :t)",
              {"k": key, "r": room, "s": s.lo, "o": s.hi, "v": ver, "p": p, "h": "0" * 64, "t": s.ended})
    lane = _col(_get(live, "game", match_id=mid), live.ids["slo"])["lanes"]["seat"]
    assert lane["mod_version"] == "1.41.2", lane
    assert [r["mod_version"] for r in lane["records"]] == ["1.41.2", "1.41.1", "1.41.0"], lane
