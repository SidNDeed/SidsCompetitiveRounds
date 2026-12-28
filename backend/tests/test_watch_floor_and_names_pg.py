"""Watching a match: the room's protocol floor after the grant's wait, and the watchers' names in one read, on PostgreSQL.

  PF1  an attest raises the room's floor while the grant waits for its locks: 426, and no seat is written;
  PF2  a client at the raised floor is granted;
  VN1  two watchers taken in one validation: their names come from one statement, each to its own entry, and an entry that is
       refused has none."""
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
ASKED_AGAIN = 'req.client_protocol < int(game["protocol_min"] or 1):'


def grant(seat_id, protocol, mp):
    """A grant whose wait for the locks sees the floor rise to SPECTATE_PROTOCOL_FF_OFF: (status, live seats of the game)."""
    w = rep._LiveWatch(seat_id, "K3")
    rep._lab_sql("DELETE FROM spectate_leases WHERE game_id = $1 RETURNING 1", w.wid)
    rep._lab_sql("UPDATE spectate_games SET last_attest_at = NOW(), last_battle_at = NOW(), room_region = 'eu',"
                 " spectator_cap = 4 WHERE id = $1 RETURNING 1", w.wid)
    real = main._identity_lock_many

    async def wait(db, ids, *a, **kw):
        got = await real(db, ids, *a, **kw)
        conn = await asyncpg.connect(rep.PLAIN_DSN, server_settings={"search_path": rep._LAB["schema"]})
        try:
            assert await conn.execute("UPDATE spectate_games SET protocol_min = $2 WHERE id = $1", w.wid,
                                      main.SPECTATE_PROTOCOL_FF_OFF) == "UPDATE 1"
        finally:
            await conn.close()
        return got

    async def ready(db, game):
        return True, ""
    mp.setattr(main, "_identity_lock_many", wait)
    mp.setattr(main, "_spectate_game_ready", ready)      # its own questions (attests, consent) are not this case's
    body = main.SpectateGrantBody(steam_id=seat_id, game_id=str(w.wid), client_protocol=protocol)
    try:
        rep._lab_call(lambda db: main.spectate_grant(body, request=None, db=db))
        status = 200
    except HTTPException as ex:
        status = ex.status_code
    return status, rep._lab_sql("SELECT count(*) FROM spectate_leases WHERE game_id = $1", w.wid)


def raised(seat_id, mp):
    got = grant(seat_id, main.SPECTATE_PROTOCOL, mp)
    assert got == (426, 0), ("PF1", got)


def test_the_floor_is_asked_after_the_wait(lab, seat, monkeypatch):
    raised(seat, monkeypatch)


def test_a_client_at_the_floor_is_granted(lab, seat, monkeypatch):
    assert grant(seat, main.SPECTATE_PROTOCOL_FF_OFF, monkeypatch) == (200, 1), "PF2"


def test_without_the_question_it_is_seen(lab, seat, monkeypatch):
    mutant(monkeypatch, main, "spectate_grant", [(ASKED_AGAIN, "False:")])
    with red("PF1"):
        raised(seat, monkeypatch)


def named(seat_id):
    w, d = rep._LiveWatch(seat_id, "K3"), rep.STEAM["D"]
    rep._lab_sql("UPDATE spectate_leases SET revoked_at = NOW() WHERE spectator_steam_id = $1 AND revoked_at IS NULL"
                 " RETURNING 1", d)
    rep._lab_sql("INSERT INTO spectate_leases (id, token_hash, game_id, spectator_steam_id, issued_at, join_expires_at,"
                 " heartbeat_expires_at, protocol) SELECT gen_random_uuid(), md5(random()::text), game_id, $2, NOW(),"
                 " join_expires_at, heartbeat_expires_at, protocol FROM spectate_leases WHERE game_id = $1 RETURNING 1", w.wid, d)
    entries = [(3, d), (4, seat_id), (5, rep.STEAM["E"])]      # E holds no seat here
    body = main.SpectateValidateBody(steam_id=rep.STEAM["A"], room_name=w.room,
                                     spectators=[{"actor_number": n, "steam_id": s} for n, s in entries])
    reads = []

    async def go(db):
        real = db.execute

        async def execute(stmt, *a, **kw):
            if "display_name" in str(stmt):
                reads.append(str(stmt))
            return await real(stmt, *a, **kw)
        db.execute = execute
        return await main.spectate_validate(body, request=None, db=db)
    got = [(r["actor_number"], r["ok"], r["display_name"]) for r in rep._lab_call(go)["results"]]
    assert got == [(3, True, rep.NAME["D"]), (4, True, ""), (5, False, "")], ("VN1 names", got)
    assert len(reads) == 1, ("VN1", len(reads))


def test_the_names_come_in_one_read(lab, seat):
    named(seat)


def test_a_read_for_each_is_seen(lab, seat, monkeypatch):
    mutant(monkeypatch, main, "spectate_validate", [
        ("        results.append(", "            await db.execute(text(\"SELECT display_name FROM players WHERE steam_id = :s\"),"
                                    " {\"s\": entry.steam_id})\n        results.append(")])
    with red("VN1"):
        named(seat)
