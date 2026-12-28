"""Watching a match: a heartbeat renews only a seat that stands at that moment (POST /api/v1/spectate/heartbeat), on PostgreSQL.

Something ends the seat between the route's reading and its renewal: the scene writes it from a second connection where the
route asks for the fighters' consent, which lies between the two.
  HB1  nothing ended it: the answer is ok and the seat's time moves on;
  HB2  it was revoked: 410, and its time is not moved;
  HB3  it ran out: 410, the same;
  HB4  its match was closed: 410, the same."""
import os
import sys

import asyncpg
import pytest
from fastapi import HTTPException

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, "..", "api"), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import main  # noqa: E402
import test_session_report_pg as rep  # noqa: E402
from mail_watch_kit import mutant, red  # noqa: E402
from test_session_report_pg import lab, seat, session_ok  # noqa: E402,F401

pytestmark = rep.pytestmark
LEASE = "UPDATE spectate_leases SET %s WHERE game_id = $1"
MEANWHILE = {"HB1": None,
             "HB2": LEASE % "revoked_at = clock_timestamp()",
             "HB3": LEASE % "heartbeat_expires_at = clock_timestamp() - interval '1 second'",
             "HB4": "UPDATE spectate_games SET ended_at = clock_timestamp() WHERE id = $1"}


def beat(tag, seat_id, mp):
    """One heartbeat with MEANWHILE[tag] written between the reading and the renewal: (status, the seat's time after)."""
    w = rep._LiveWatch(seat_id, "K3")
    rep._lab_sql("UPDATE spectate_games SET last_attest_at = NOW(), last_battle_at = NOW() WHERE id = $1 RETURNING 1", w.wid)
    rep._lab_sql(LEASE % "heartbeat_expires_at = NOW() + interval '5 seconds'" + " RETURNING 1", w.wid)
    lease = rep._lab_sql("SELECT id::text FROM spectate_leases WHERE game_id = $1", w.wid)
    real = main._spectate_consent_withheld

    async def then(db, game):
        if MEANWHILE[tag]:
            conn = await asyncpg.connect(rep.PLAIN_DSN, server_settings={"search_path": rep._LAB["schema"]})
            try:
                assert await conn.execute(MEANWHILE[tag], w.wid) == "UPDATE 1"
            finally:
                await conn.close()
        return await real(db, game)
    mp.setattr(main, "_spectate_consent_withheld", then)
    body = main.SpectateLeaseBody(steam_id=seat_id, lease_id=lease)
    try:
        rep._lab_call(lambda db: main.spectate_heartbeat(body, request=None, db=db))
        status = 200
    except HTTPException as ex:
        status = ex.status_code
    left, ended = (rep._lab_sql("SELECT %s FROM spectate_leases WHERE game_id = $1" % what, w.wid)
                   for what in ("EXTRACT(EPOCH FROM heartbeat_expires_at - clock_timestamp())", "revoked_at IS NOT NULL"))
    return status, float(left) > 30, ended


def scene(tag, seat_id, mp):
    want = (200, True, False) if tag == "HB1" else (410, False, True)
    got = beat(tag, seat_id, mp)
    assert got == want, (tag, got)


@pytest.mark.parametrize("tag", sorted(MEANWHILE))
def test_a_heartbeat_renews_what_stands(lab, seat, monkeypatch, tag):
    scene(tag, seat, monkeypatch)


@pytest.mark.parametrize("tag,rule", [
    ("HB2", " AND l.revoked_at IS NULL"),
    ("HB3", " AND l.heartbeat_expires_at > clock_timestamp()"),
    ("HB4", " AND g.ended_at IS NULL"),
])
def test_each_rule_is_seen(lab, seat, monkeypatch, tag, rule):
    mutant(monkeypatch, main, "spectate_heartbeat", [(rule, "")])
    with red(tag):
        scene(tag, seat, monkeypatch)
