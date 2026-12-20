"""Lane DX against a real PostgreSQL 16; the unit cases are in
test_admin_cheat_page_r2_DX.py.

  * D12: a game selector holding a NUL, sent after sixteen other query names,
    is answered with the audited 400 and its row is committed (the NUL
    stored as U+FFFD), not 503 `audit_unavailable`;
  * D4: while a second session holds a lock on admin_users, the operator
    command refuses within the limits with one plain line naming the cause,
    never an escaped database exception;
  * D6: a counting role granted only the match columns a sitting statement
    reads (and created_at) can run that statement's anchored text.

The schema is the combat evidence lane's build (combat_evidence_pg.case), as
test_admin_cheat_page_db.py uses it, whose helpers are imported. Live cases
FAIL rather than skip unless SEAT_EVIDENCE_TEST_PG_OPTOUT=1
(seat_evidence_pg.require_live_pg). On the dev seat SEAT_EVIDENCE_TEST_PG_DSN
names this lane's own throwaway database on the local test server's second
port (55433). Steam ids are synthetic 16-digit ids; every name is made up.
"""

import asyncio
import os
import sys
import time
import types
import uuid

import pytest
from sqlalchemy import text

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp  # noqa: E402
import seat_evidence_pg as sp  # noqa: E402
import test_admin_cheat_page_db as cdb  # noqa: E402

ROOT = cp.API_ROOT
JUNK = {"x%02d" % i: "1" for i in range(20)}


@pytest.fixture(scope="module")
def live():
    sp.require_live_pg()
    import combat_evidence_pg as cpg
    import database
    import main
    loop = asyncio.new_event_loop()
    cmgr = cpg.case("cheatr2dx")
    c, sm, _snaps = loop.run_until_complete(cmgr.__aenter__())
    mp = pytest.MonkeyPatch()

    async def _db():
        async with sm() as s:
            yield s
    try:
        mp.setenv("API_SECRET_KEY", cdb.KEY)
        mp.setenv("CHEAT_PAGE_BASE_URL", "https://page.example.invalid")
        mp.setitem(main.app.dependency_overrides, database.get_db, _db)
        mp.setattr(cp, "loaded_rules", lambda: ("loaded", cdb._RS(), None))
        admin = loop.run_until_complete(cdb._make_admin(sm))
        token, _exp = cp.mint_token(admin, cdb.S_ADMIN, cdb.D_ADMIN, 2)
        yield types.SimpleNamespace(run=loop.run_until_complete, sm=sm, token=token, admin=admin, mp=mp)
    finally:
        mp.undo()
        loop.run_until_complete(cmgr.__aexit__(None, None, None))
        loop.close()


# -- D12 ----------------------------------------------------------------------------------------------------

def test_d12_live_a_nul_in_a_selector_after_sixteen_names_is_the_audited_400(live):
    mark = "dx" + uuid.uuid4().hex[:8]
    q = dict(JUNK, match_id=mark + "\x00cd")
    got = live.run(cdb._call(ROOT + "/game", live.token, **q))
    assert got == (400, {"detail": "bad_argument (match_id)"}), got

    async def rows():
        async with live.sm() as db:
            return (await db.execute(text(
                "SELECT details->'asked'->>'match_id' m, details->>'nul_replaced' n FROM admin_actions "
                "WHERE details->'asked'->>'match_id' LIKE :p"), {"p": mark + "%"})).all()
    got_rows = live.run(rows())
    assert [tuple(r) for r in got_rows] == [(mark + "\ufffdcd", "true")], got_rows


# -- D4 -----------------------------------------------------------------------------------------------------

def test_d4_live_a_lock_on_admin_users_is_one_plain_refusal_of_the_operator_command(live, capsys):
    import database
    live.mp.setattr(database, "async_session", live.sm)

    async def go():
        async with live.sm() as locker:
            await locker.execute(text("LOCK TABLE admin_users IN ACCESS EXCLUSIVE MODE"))
            t = time.monotonic()
            try:
                code = await asyncio.wait_for(cp._mint_cli(cdb.S_ADMIN, 1), 20)
            except asyncio.TimeoutError:
                code = "no end within 20 s"
            except BaseException as e:                  # noqa: BLE001 -- an escape is the red case
                code = ("raised", type(e).__name__)
            took = time.monotonic() - t
            await locker.rollback()
        return code, took
    code, took = live.run(go())
    out = capsys.readouterr()
    assert code == 1, (code, took, out.err[-400:])
    assert took < 12, took                               # the 5 s limits, with slack for the run
    assert out.out == "" and out.err.splitlines() == [
        "refused: the account check was cut by the time limits (a lock held on its table, or a slow statement); "
        "no token is given"], out.err


# -- D6 -----------------------------------------------------------------------------------------------------

def test_d6_live_a_role_granted_only_the_read_columns_runs_the_anchored_text(live):
    import review_calibrate as rc
    from datetime import datetime, timezone
    role = "r2dx_counter_" + uuid.uuid4().hex[:8]
    probe = ("SELECT count(*) AS n FROM matches m WHERE m.photon_room_id = :room "
             "AND m.ended_at <= now()")
    sent = rc.anchored_sitting_sql(probe)
    assert sent is not None

    async def go():
        async with live.sm() as db:
            schema = (await db.execute(text("SELECT current_schema()"))).scalar()
            await db.execute(text("CREATE ROLE %s NOLOGIN" % role))
            await db.execute(text('GRANT USAGE ON SCHEMA "%s" TO %s' % (schema, role)))
            await db.execute(text("GRANT SELECT (created_at, ended_at, photon_room_id) ON matches TO %s" % role))
            await db.commit()
        try:
            async with live.sm() as db:
                await db.execute(text("SET LOCAL ROLE %s" % role))
                try:
                    n = (await db.execute(text(sent), {"room": "r2dx-none",
                                                       "calib_anchor": datetime.now(timezone.utc)})).scalar()
                    got = ("ok", n)
                except Exception as e:                  # noqa: BLE001 -- a refusal is the red case
                    got = ("failed", type(getattr(e, "orig", e)).__name__)
                await db.rollback()
            return schema, got
        finally:
            async with live.sm() as db:
                await db.execute(text("REVOKE ALL ON matches FROM %s" % role))
                await db.execute(text('REVOKE ALL ON SCHEMA "%s" FROM %s' % (schema, role)))
                await db.execute(text("DROP ROLE %s" % role))
                await db.commit()
    schema, got = live.run(go())
    assert got == ("ok", 0), (schema, got, sent)
