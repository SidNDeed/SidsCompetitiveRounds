"""Lane D of ORDER-R2 against a real PostgreSQL 16 (the cheat page's door and
the counting tool's anchored sitting statement); the unit cases are in
test_admin_cheat_page_r2_D.py.

  * 13: a change committed by a second session between the door's reads
    (the account loses its Discord link and joins the roster in ONE
    transaction) never admits the account: the link and the roster are read
    in one statement, one snapshot;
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
import seat_evidence_pg as sp  # noqa: E402
import test_admin_cheat_page_db as cdb  # noqa: E402

ROOT = cp.API_ROOT
S_LATE, D_LATE = "1000000000009401", "900000000000009401"     # made up
S_P1, S_P2 = "1000000000009411", "1000000000009412"


@pytest.fixture(scope="module")
def live():
    sp.require_live_pg()
    import combat_evidence_pg as cpg
    import database
    import main
    loop = asyncio.new_event_loop()
    cmgr = cpg.case("cheatr2d")
    c, sm, _snaps = loop.run_until_complete(cmgr.__aenter__())
    mp = pytest.MonkeyPatch()
    stmts = []
    engine = sm.kw["bind"]

    def record(conn, cursor, statement, params, context, executemany):
        stmts.append(" ".join(statement.split()))

    event.listen(engine.sync_engine, "before_cursor_execute", record)

    async def _db():
        async with sm() as s:
            yield s
    try:
        mp.setenv("API_SECRET_KEY", cdb.KEY)
        mp.setitem(main.app.dependency_overrides, database.get_db, _db)
        mp.setattr(cp, "loaded_rules", lambda: ("loaded", cdb._RS(), None))
        admin = loop.run_until_complete(cdb._make_admin(sm))
        token, _exp = cp.mint_token(admin, cdb.S_ADMIN, cdb.D_ADMIN, 2)
        yield types.SimpleNamespace(run=loop.run_until_complete, sm=sm, stmts=stmts, token=token, admin=admin)
    finally:
        mp.undo()
        event.remove(engine.sync_engine, "before_cursor_execute", record)
        loop.run_until_complete(cmgr.__aexit__(None, None, None))
        loop.close()


# -- 13 ---------------------------------------------------------------------------------------------

class _Between:
    """A session whose FIRST statement that names `players` is followed,
    before its next statement, by `change` committed on a second session."""

    def __init__(self, db, change):
        self.db, self.change, self.done = db, change, False

    async def execute(self, stmt, params=None):
        res = await self.db.execute(stmt, params)
        if not self.done and "players" in str(stmt):
            self.done = True
            await self.change()
        return res


async def _linked_account(sm, steam, discord_id):
    import main
    async with sm() as db:
        p = await main.get_or_create_player(db, steam, "Made-up linked " + steam[-4:])
        await db.commit()
        await db.execute(text("UPDATE players SET discord_id = :d WHERE id = :i"), {"d": discord_id, "i": p.id})
        await db.commit()
        return str(p.id)


def test_13_live_a_commit_between_the_link_and_the_roster_reads_never_admits(live):
    async def go():
        account = await _linked_account(live.sm, S_LATE, D_LATE)

        async def unlink_and_grant():
            async with live.sm() as other:
                await other.execute(text("UPDATE players SET discord_id = NULL WHERE id = CAST(:i AS uuid)"),
                                    {"i": account})
                await other.execute(text("INSERT INTO admin_users (steam_id) VALUES (:s)"), {"s": S_LATE})
                await other.commit()
        async with live.sm() as db:
            w = _Between(db, unlink_and_grant)
            got = await cp.account_admits(w, account, S_LATE, D_LATE)
            await db.rollback()
        async with live.sm() as db:
            now = (await db.execute(text(
                "SELECT (SELECT discord_id FROM players WHERE id = CAST(:i AS uuid)) d, "
                "EXISTS (SELECT 1 FROM admin_users WHERE steam_id = :s) a"), {"i": account, "s": S_LATE})).first()
        return w.done, got, tuple(now)
    done, got, now = live.run(go())
    assert done and now == (None, True)                       # the change did commit between the reads
    # before the change: linked, off the roster; after it: unlinked, on the roster. Never both at once.
    assert got is not None, "admitted an account that was never linked and on the roster at once"
    assert got == "not_admin"


def test_13_live_a_linked_admin_is_admitted_control(live):
    async def go():
        async def nothing():
            pass
        async with live.sm() as db:
            w = _Between(db, nothing)
            got = await cp.account_admits(w, live.admin, cdb.S_ADMIN, cdb.D_ADMIN)
            await db.rollback()
        return w.done, got
    assert live.run(go()) == (True, None)


# -- 17 ---------------------------------------------------------------------------------------------

def test_17_live_a_lock_on_admin_actions_is_503_slow_and_no_data_statement_runs(live):
    code = "abcdef" + uuid.uuid4().hex[:6]

    async def go():
        async with live.sm() as locker:
            await locker.execute(text("LOCK TABLE admin_actions IN ACCESS EXCLUSIVE MODE"))
            n0 = len(live.stmts)
            t = time.monotonic()
            try:
                got = await asyncio.wait_for(cdb._call(ROOT + "/game", live.token, match_id=code), 20)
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
    got = live.run(cdb._call(ROOT + "/game", live.token, match_id=code))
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
