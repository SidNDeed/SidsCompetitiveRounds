"""Round rx, lane SV7, against a real PostgreSQL 16: the game passes and views (rx lines 30, 31, 41, 45-49).
The set-up is round rt's and rv's (test_admin_cheat_page_rt_sv_g_db.py, test_admin_cheat_page_rv_sv_db.py),
imported whole; its seeding writes the active revision's row naming REV. Each test named test_rx_<n>_... is
the proof of rx.out physical line n. Payloads and rule ids are MADE UP; the players are the set-up's own.
"""
import json
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import combat_evidence as cbe  # noqa: E402
import identity_clock_evidence as ice  # noqa: E402
import seat_evidence as se  # noqa: E402
from test_admin_cheat_page_r2_G_db import REV, Seed  # noqa: E402
from test_admin_cheat_page_rt_sv_g_db import FINE, FULL, _game, _rec, live, whole  # noqa: E402,F401
from test_admin_cheat_page_rv_sv_db import _db, _flag_rule, _ice_game, _one, _seat_finding  # noqa: E402

OLD = "r0rxsv7old"                  # a made-up older revision


def _scalar(s, sql, **p):
    return s._do(sql, p)


# -- line 30: a posted finding that moves games with identical details requeues its Discord post -----------------

def test_rx_30_a_move_with_unchanged_details_requeues_the_post(live):
    s, g1, key = _game(live, "seat")
    g2 = s.match()
    fid = _seat_finding(s, g1, key, "r0rxsv701", '{"items": [{"ms": 4}]}')
    assert _db(live, lambda db: se.post_finding(db, fid, _flag_rule("r0rxsv701"))) == "posted"
    s._do("UPDATE flagged_matches SET discord_posted_at = now()", {})
    rev0 = _scalar(s, "SELECT discord_evidence_revision FROM flagged_matches")
    s._do("UPDATE seat_evidence_findings SET match_id = CAST(:m AS uuid) WHERE id = :i", {"m": g2, "i": fid})
    assert _db(live, lambda db: se.post_finding(db, fid, _flag_rule("r0rxsv701"))) == "updated"
    assert str(_scalar(s, "SELECT match_id FROM flagged_matches")) == g2
    assert _scalar(s, "SELECT discord_posted_at IS NULL FROM flagged_matches") is True
    assert _scalar(s, "SELECT discord_evidence_revision FROM flagged_matches") == rev0 + 1


def test_rx_30_a_repost_that_changes_nothing_keeps_the_post_control(live):
    s, g1, key = _game(live, "seat")
    fid = _seat_finding(s, g1, key, "r0rxsv702", '{"items": [{"ms": 4}]}')
    _db(live, lambda db: se.post_finding(db, fid, _flag_rule("r0rxsv702")))
    s._do("UPDATE flagged_matches SET discord_posted_at = now()", {})
    rev0 = _scalar(s, "SELECT discord_evidence_revision FROM flagged_matches")
    _db(live, lambda db: se.post_finding(db, fid, _flag_rule("r0rxsv702")))
    assert _scalar(s, "SELECT discord_posted_at IS NOT NULL FROM flagged_matches") is True
    assert _scalar(s, "SELECT discord_evidence_revision FROM flagged_matches") == rev0


# -- line 41: a late worker of another revision deletes nothing of the active revision's game -----------------------

def _seat_rs(rev, seen):
    def evaluate_game(records, match, registry):
        seen.append(len(records))
        return [], 0, 0
    return types.SimpleNamespace(rev=rev, params=None, game_rules=[], rule=lambda _i: None,
                                 evaluate_game=evaluate_game)


def test_rx_41_an_older_game_worker_writes_nothing(live):
    s, mid, key = _game(live, "seat", lo_payload=FINE["seat"], hi_payload=FINE["seat"])
    s._do("UPDATE seat_evidence_games SET finalized_at = NULL, evaluated_rev = NULL", {})
    fid = _seat_finding(s, mid, key, "r0rxsv703", '{"items": [{"ms": 4}]}')      # the active revision's
    seen = []
    got = _db(live, lambda db: se.evaluate_one(db, key, s.lo, s.hi, set(), _seat_rs(OLD, seen)))
    assert got is None and seen == [], got
    assert _scalar(s, "SELECT count(*) FROM seat_evidence_findings WHERE id = :i", i=fid) == 1
    assert _scalar(s, "SELECT evaluated_rev FROM seat_evidence_games") is None


def test_rx_41_the_active_revision_s_worker_cleans_up_as_before_control(live):
    s, mid, key = _game(live, "seat", lo_payload=FINE["seat"], hi_payload=FINE["seat"])
    s._do("UPDATE seat_evidence_games SET finalized_at = NULL, evaluated_rev = NULL", {})
    fid = _seat_finding(s, mid, key, "r0rxsv704", '{"items": [{"ms": 4}]}')
    seen = []
    got = _db(live, lambda db: se.evaluate_one(db, key, s.lo, s.hi, set(), _seat_rs(REV, seen)))
    assert got[0] in ("final", "evaluated") and seen == [2]
    assert _scalar(s, "SELECT count(*) FROM seat_evidence_findings WHERE id = :i", i=fid) == 0


# -- line 45 (combat): a stored JSON string holding a combat record is decoded once in the pass ---------------------

def test_rx_45_the_combat_pass_reads_a_stored_string_as_unreadable(live):
    s, _mid, key = _game(live, "combat", hi_payload=json.dumps(FINE["combat"]))
    s._do("UPDATE combat_games SET finalized_at = NULL, evaluated_rev = NULL, readiness_sig = NULL", {})
    calls = []
    rs = types.SimpleNamespace(rev=REV, rule=lambda _i: None,
                               evaluate_combat=lambda records: calls.append(len(records)) or ([], 0, 0))
    _db(live, lambda db: cbe.evaluate_game(db, key, s.lo, s.hi, rs))
    faults = live.run(_one(live, "SELECT CAST(record_faults AS text) f FROM combat_games"))["f"]
    assert json.loads(faults).get("derive") == "RecordUnreadable" and calls == [], faults


# -- line 46: a malformed seat record supplies no projected build to the identity pass ------------------------------

def _ice_build_rs(seen):
    def evaluate_identity(views, regs):
        seen.append([v["seat_build"] for v in views])
        return [], 0, 0
    return types.SimpleNamespace(rev=REV, params=None, rule=lambda _i: None, evaluate_identity=evaluate_identity)


def _own_seat_record(s, key, mid, payload):
    room = s._do("SELECT photon_room_id FROM matches WHERE id = :m", {"m": mid})
    _rec(s, "seat", key, room, s.hi, s.lo, payload)          # hi's own seat record (hi's identity record's own)
    s._do("UPDATE seat_evidence SET build_version = '9.9.9', build_variant = 'STANDALONE', "
          " build_commit = 'abcdef999999' WHERE seat_player_id = :s", {"s": s.hi})


def test_rx_46_a_malformed_own_seat_record_makes_the_game_unreadable(live):
    s, mid, key = _ice_game(live)
    s._do("DELETE FROM identity_clock_evidence WHERE seat_player_id = :s", {"s": s.lo})    # only A's record
    _own_seat_record(s, key, mid, whole("seat", drift=7))
    seen = []
    got = _db(live, lambda db: ice.ice_evaluate_one(db, key, s.lo, s.hi, {}, _ice_build_rs(seen)))
    assert got == ("unreadable", 0, 0, False) and seen == [], (got, seen)


def test_rx_46_a_whole_own_seat_record_states_its_build_control(live):
    s, mid, key = _ice_game(live)
    s._do("DELETE FROM identity_clock_evidence WHERE seat_player_id = :s", {"s": s.lo})
    _own_seat_record(s, key, mid, FINE["seat"])
    seen = []
    got = _db(live, lambda db: ice.ice_evaluate_one(db, key, s.lo, s.hi, {}, _ice_build_rs(seen)))
    assert got[0] in ("final", "evaluated") and seen == [[("9.9.9", "STANDALONE", "abcdef999999", "")]], seen


# -- line 47: a record the purge never touched must hold its purgeable fields ---------------------------------------

def _without(lane, names):
    return json.dumps({k: v for k, v in FULL[lane].items() if k not in names})


def test_rx_47_an_identity_record_missing_every_purgeable_field_is_unreadable(live):
    s, _mid, key = _ice_game(live, own=_without("identity_clock", ice.ICE_PURGED_LISTS))
    seen = []
    got = _db(live, lambda db: ice.ice_evaluate_one(db, key, s.lo, s.hi, {}, _ice_build_rs(seen)))
    assert got == ("unreadable", 0, 0, False) and seen == [], (got, seen)


def test_rx_47_the_same_record_after_the_purge_is_read_control(live):
    s, _mid, key = _ice_game(live, own=_without("identity_clock", ice.ICE_PURGED_LISTS))
    s._do("UPDATE identity_clock_evidence SET lists_purged_at = now() WHERE seat_player_id = :s", {"s": s.hi})
    got = _db(live, lambda db: ice.ice_evaluate_one(db, key, s.lo, s.hi, {}, _ice_build_rs([])))
    assert got[0] != "unreadable", got


def test_rx_47_swept_a_seat_record_missing_its_lists_is_unreadable(live):
    s, mid, key = _game(live, "seat", lo_payload=FINE["seat"], hi_payload=_without("seat", se.LIST_ORDER))
    s._do("UPDATE seat_evidence_games SET finalized_at = NULL, evaluated_rev = NULL", {})
    seen = []
    got = _db(live, lambda db: se.evaluate_one(db, key, s.lo, s.hi, set(), _seat_rs(REV, seen)))
    assert got == ("unreadable", 0, 0, False) and seen == [], got


# -- line 48: one seat's malformed combat record leaves the other seat's one-sided view ----------------------------

def test_rx_48_the_combat_view_keeps_the_healthy_seat(live):
    _s, _mid, key = _game(live, "combat", lo_payload='{"made_up": 1}')
    (g,) = _db(live, lambda db: cbe.admin_view(db, stable_game_key=key))["games"]
    assert g["view_not_run"] is None and g["view"] is not None and g["view"]["records"] == 1, g["view_not_run"]
    assert sum(1 for r in g["records"] if r.get("record_unreadable")) == 1


def test_rx_48_both_records_malformed_show_no_view_control(live):
    _s, _mid, key = _game(live, "combat", lo_payload='{"made_up": 1}', hi_payload='"words"')
    (g,) = _db(live, lambda db: cbe.admin_view(db, stable_game_key=key))["games"]
    assert g["view"] is None and g["view_not_run"] == "record_unreadable"


# -- line 49: before attachment, records naming different rooms are never paired ------------------------------------

def _unattached(live, same_room):
    s = Seed(live)
    key = "rxsv7_unattached"
    room_a, room_b = s.room(), s.room()
    _rec(s, "identity_clock", key, room_a, s.lo, s.hi, FINE["identity_clock"])
    _rec(s, "identity_clock", key, room_a if same_room else room_b, s.hi, s.lo, FINE["identity_clock"])
    return s, key


def test_rx_49_two_rooms_pair_nothing_in_the_pass_or_the_view(live):
    s, key = _unattached(live, same_room=False)
    _db(live, lambda db: ice.ice_evaluate_one(db, key, s.lo, s.hi, {}, _ice_build_rs([])))
    assert live.run(_one(live, "SELECT paired_points FROM identity_clock_games"))["paired_points"] == 0
    (g,) = _db(live, lambda db: ice.ice_admin_view(db, stable_game_key=key))["games"]
    assert g["paired_points"] == 0, g["paired_points"]


def test_rx_49_one_room_pairs_as_before_control(live):
    s, key = _unattached(live, same_room=True)
    _db(live, lambda db: ice.ice_evaluate_one(db, key, s.lo, s.hi, {}, _ice_build_rs([])))
    assert live.run(_one(live, "SELECT paired_points FROM identity_clock_games"))["paired_points"] > 0


# -- line 31: the historical replay of games judged with a third account's relayed build ----------------------------

def _third_account_game(live, purge=False):
    s, mid, key = _ice_game(live)
    s._do("UPDATE identity_clock_games SET finalized_at = now(), evaluated_rev = :r, signature = 'made-up', "
          " match_id = CAST(:m AS uuid)", {"r": REV, "m": mid})
    room = s._do("SELECT photon_room_id FROM matches WHERE id = :m", {"m": mid})
    _rec(s, "seat", key, room, live.ids["c"], s.lo, whole("seat", other_build="9.9.9|STANDALONE|abcdef999999"))
    s._do("INSERT INTO seat_evidence_findings (scope, domain, dedup_key, rule_id, rules_rev, match_id, details) "
          "VALUES ('game', 'seat', :d, 'r0rxsv705', :r, CAST(:m AS uuid), CAST('{\"items\": []}' AS jsonb))",
          {"d": ice.ice_dedup_key(key, s.lo, s.hi), "r": REV, "m": mid})
    if purge:
        s._do("UPDATE identity_clock_evidence SET lists_purged_at = now()", {})
    s._do("DELETE FROM runtime_settings WHERE key = :k", {"k": se.ICE_RELAY_REPLAY_KEY})
    return s, key


def _state(seen):
    rs = _ice_build_rs(seen)
    rs.horizon_days = lambda: 30
    return types.SimpleNamespace(word=REV, ruleset=rs)


def test_rx_31_the_first_pass_reopens_and_judges_the_game_again_once(live):
    s, key = _third_account_game(live)
    s._do("INSERT INTO runtime_settings (key, value) VALUES ('identity_clock_evidence_worker', '1') "
          "ON CONFLICT (key) DO UPDATE SET value = '1'", {})
    seen = []
    first = live.run(ice.ice_games_pass(live.sm, _state(seen)))
    assert first.get("relay_replay") == {"reopened": 1, "findings_retired": 0}, first
    assert seen, first                                          # judged again under the corrected read
    again = live.run(ice.ice_games_pass(live.sm, _state([])))
    assert "relay_replay" not in again                          # once per database


def test_rx_31_a_purged_game_s_unposted_findings_are_retired_never_deleted(live):
    # ruling R2 (MR4): the replay never deletes a finding; one it cannot judge again is kept, with its reason,
    # and the cheat page no longer counts it
    import admin_cheat_page as cp
    s, key = _third_account_game(live, purge=True)
    d = ice.ice_dedup_key(key, s.lo, s.hi)

    async def counted(db):
        return (await cp._cp_rows(db, cp.HISTORY_SQL, {"rev": REV}))[0]["n_loaded"]
    before = _db(live, counted)
    got = live.run(ice.ice_relay_replay(live.sm, _state([]).ruleset))
    assert got == {"reopened": 1, "findings_retired": 1}, got
    assert _scalar(s, "SELECT count(*) FROM seat_evidence_findings WHERE dedup_key = :d", d=d) == 1
    assert _scalar(s, "SELECT retired_reason FROM seat_evidence_findings WHERE dedup_key = :d",
                   d=d) == ice.ICE_RELAY_RETIRED
    assert _db(live, counted) == before - 1                 # the page's count leaves it out


def test_rx_31_a_posted_finding_of_a_purged_game_stays_live_control(live):
    s, key = _third_account_game(live, purge=True)
    d = ice.ice_dedup_key(key, s.lo, s.hi)
    s._do("UPDATE seat_evidence_findings SET flag_id = gen_random_uuid() WHERE dedup_key = :d", {"d": d})
    got = live.run(ice.ice_relay_replay(live.sm, _state([]).ruleset))
    assert got == {"reopened": 1, "findings_retired": 0}, got
    assert _scalar(s, "SELECT retired_reason IS NULL FROM seat_evidence_findings WHERE dedup_key = :d",
                   d=d) is True


def test_rx_31_a_game_with_no_third_account_is_left_alone_control(live):
    s, mid, key = _ice_game(live)
    s._do("UPDATE identity_clock_games SET finalized_at = now(), evaluated_rev = :r", {"r": REV})
    s._do("DELETE FROM runtime_settings WHERE key = :k", {"k": se.ICE_RELAY_REPLAY_KEY})
    got = live.run(ice.ice_relay_replay(live.sm, _state([]).ruleset))
    assert got == {"reopened": 0, "findings_retired": 0}
    assert _scalar(s, "SELECT finalized_at IS NOT NULL FROM identity_clock_games") is True
