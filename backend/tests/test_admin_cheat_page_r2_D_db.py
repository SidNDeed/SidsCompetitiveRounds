"""Lane D of ORDER-R2 against a real PostgreSQL 16 (a cheat read's audit row
and the counting tool's anchored sitting statement); the unit cases are in
test_admin_cheat_page_r2_D.py. The reads are called as the tab's door calls
them, for an admin it has already verified (cheat_page_direct).

  * 17: while a second session holds a lock on admin_actions, a read of one
    game answers 503 `cheat_page_slow` within the reads' limits and runs no
    data statement; without the lock the same read writes its row (control);
  * 40: the anchored sitting text reads no match created after the anchor,
    though it ended before it.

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
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import event, text

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp  # noqa: E402
import cp_active  # noqa: E402
import cheat_page_direct  # noqa: E402
import seat_evidence_pg as sp  # noqa: E402
import test_admin_cheat_page_db as cdb  # noqa: E402

S_P1, S_P2 = "1000000000009411", "1000000000009412"


@pytest.fixture(scope="module")
def live():
    sp.require_live_pg()
    import combat_evidence_pg as cpg
    loop = asyncio.new_event_loop()
    cmgr = cpg.case("cheatr2d")
    c, sm, _snaps = loop.run_until_complete(cmgr.__aenter__())
    mp = pytest.MonkeyPatch()
    stmts = []
    engine = sm.kw["bind"]

    def record(conn, cursor, statement, params, context, executemany):
        stmts.append(" ".join(statement.split()))

    event.listen(engine.sync_engine, "before_cursor_execute", record)
    try:
        cp_active.use(mp, lambda: ("loaded", cdb._RS(), None))
        admin = loop.run_until_complete(cdb._make_admin(sm))
        yield types.SimpleNamespace(run=loop.run_until_complete, sm=sm, stmts=stmts, admin=admin)
    finally:
        mp.undo()
        event.remove(engine.sync_engine, "before_cursor_execute", record)
        loop.run_until_complete(cmgr.__aexit__(None, None, None))
        loop.close()


# -- 17 ---------------------------------------------------------------------------------------------

def test_17_live_a_lock_on_admin_actions_is_503_slow_and_no_data_statement_runs(live):
    code = "abcdef" + uuid.uuid4().hex[:6]

    async def go():
        async with live.sm() as locker:
            await locker.execute(text("LOCK TABLE admin_actions IN ACCESS EXCLUSIVE MODE"))
            n0 = len(live.stmts)
            t = time.monotonic()
            try:
                got = await asyncio.wait_for(cheat_page_direct.call(live.sm, "game", cdb.S_ADMIN, match_id=code), 20)
            except asyncio.TimeoutError:
                got = "no answer within 20 s"
            took = time.monotonic() - t
            sent = list(live.stmts[n0:])
            await locker.rollback()
        return got, took, sent
    got, took, sent = live.run(go())
    assert got == (503, {"detail": "cheat_page_slow"}), (got, took)
    assert took < 12, took                                    # the 5 s limits, with slack for the run
    ins = [i for i, s in enumerate(sent) if s.startswith("INSERT INTO admin_actions")]
    assert ins, sent
    after = sent[ins[0] + 1:]
    assert not any("FROM matches" in s or s.startswith("SET TRANSACTION") for s in after), after


def test_17_live_without_the_lock_the_read_writes_its_row_and_reads_control(live):
    code = "abcdef" + uuid.uuid4().hex[:6]
    got = live.run(cheat_page_direct.call(live.sm, "game", cdb.S_ADMIN, match_id=code))
    assert got == (404, {"detail": "not_found"}), got

    async def rows():
        async with live.sm() as db:
            return (await db.execute(text(
                "SELECT count(*) FROM admin_actions WHERE details->'asked'->>'match_id' = :c"), {"c": code})).scalar()
    assert live.run(rows()) == 1


# -- 40 ---------------------------------------------------------------------------------------------

def test_40_live_the_anchored_text_reads_no_match_created_after_the_anchor(live):
    import main
    import review_calibrate as rc
    import test_title_ladder_hooks_live as lh
    anchor = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(hours=3)
    late, early = "r2dlate_" + uuid.uuid4().hex[:8], "r2dearly_" + uuid.uuid4().hex[:8]
    probe = ("SELECT count(*) AS n FROM matches m WHERE m.photon_room_id = :room "
             "AND m.is_ranked IS TRUE AND m.ended_at <= now()")

    async def go():
        async with live.sm() as db:
            a = (await main.get_or_create_player(db, S_P1, "Made-up P1")).id
            b = (await main.get_or_create_player(db, S_P2, "Made-up P2")).id
            await db.commit()
            for room, created in ((late, anchor + timedelta(hours=1)), (early, anchor - timedelta(hours=2))):
                await lh._insert(db, "matches", {
                    "player1_id": a, "player2_id": b, "photon_room_id": room, "is_ranked": True,
                    "p1_rounds_won": 5, "p2_rounds_won": 3, "winner_id": a, "reported_by": a,
                    "created_at": created, "ended_at": anchor - timedelta(hours=1)})
            await db.commit()
        sent = rc.anchored_sitting_sql(probe)
        out = {}
        async with live.sm() as db:
            for room in (late, early):
                out[room] = (await db.execute(text(sent), {"room": room, "calib_anchor": anchor})).scalar()
        return sent, out
    sent, out = live.run(go())
    assert sent is not None
    assert out[early] == 1, out                               # created and ended by the anchor: read
    assert out[late] == 0, out                                # ended before it, created after it: not read
