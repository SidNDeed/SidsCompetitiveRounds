"""How long the record of a 1v1 queue room stays (issued_room_regions), against a
real PostgreSQL built from the migrations. The row is what tells the game of a
report that waited in a player's outbox from a casual one, and every issuance
prunes the table (main._queue_stamp_room_reciprocal).

  R1  an issuance leaves a row of 45 days and one of 399, and takes one of 401;
  R2  a casual report from the room of 45 days ago is ranked by that row.

Shares the world and the calls of test_report_room_kind_pg.py.
"""
import main  # noqa: E402
import test_title_ladder_hooks_live as live  # noqa: E402
from test_report_room_kind_pg import (  # noqa: E402
    P1, P2, P3, P4, _exec, _games, _issue, _players, _report, _rows, _series, _verdict)
from test_title_ladder_hooks_live import opened  # noqa: E402,F401  (fixture)

WAITED, OLD, TOO_OLD, NEW = ("ranked_00000000002d", "ranked_00000000018f", "ranked_000000000191",
                             "ranked_0000000000ff")


async def _after_an_issuance(sm, ids):
    """Three rooms of P1 and P2, 45, 399 and 401 days old; then the queue's own
    writer gives P3 and P4 a room."""
    for room, days in ((WAITED, 45), (OLD, 399), (TOO_OLD, 401)):
        await _issue(sm, room, ids[P1], ids[P2])
        await _exec(sm, "UPDATE issued_room_regions SET issued_at = NOW() - make_interval(days => CAST(:d AS integer))"
                        " WHERE room_name = :r", d=days, r=room)
    async with sm() as db:
        for me, other in ((P3, P4), (P4, P3)):
            await live._insert(db, "ranked_queue", {"player_id": ids[me], "steam_id": me, "display_name": "A player",
                                                    "status": "matched", "matched_with": ids[other], "ready": True})
        assert await main._queue_stamp_room_reciprocal(db, ids[P3], ids[P4], NEW, "eu") is True
        await db.commit()
    return {r[0] for r in await _rows(sm, "SELECT room_name FROM issued_room_regions")}


def test_pg_r1_an_issuance_keeps_the_rows_of_the_last_four_hundred_days(opened):
    """RED BEFORE: only the new room's row is left."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            return await _after_an_issuance(sm, await _players(sm))
    assert live._run(_go()) == {WAITED, OLD, NEW}


def test_pg_r2_a_casual_report_that_waited_forty_five_days_is_ranked_by_its_room(opened):
    """RED BEFORE: stored casual, and the pair's series does not move."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            ids = await _players(sm)
            sid = await _series(sm, ids[P1], ids[P2])
            await _after_an_issuance(sm, ids)
            got = _verdict(await _report(sm, WAITED + "_120000_r1"))
            return got, [(g[1], g[2]) for g in await _games(sm)], str(sid)
    got, games, sid = live._run(_go())
    assert got == (200, "active") and games == [(True, sid)], (got, games)
