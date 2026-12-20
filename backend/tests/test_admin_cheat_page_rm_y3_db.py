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
