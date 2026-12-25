"""POINTS-TOTAL-1, T3: the *_game_points columns against a REAL PostgreSQL,
through the three real ingest handlers (submit_match, submit_team_match,
submit_ovt_match).

The schema is the ladder suite's (test_title_ladder_hooks_live._case: every
migration's DDL replayed, the ORM's tables, the mapped tables widened). That
build makes the six columns twice over (the replay of 441's ALTER and the
ORM widening), so a migration that omitted one would still pass. The case's
own step therefore DROPS the six columns and runs 441_game_points.sql WHOLE
(its own BEGIN/COMMIT and post-check): from then on the columns exist only
because the migration file made them.

  T3a  a value inside 2*own..2*own+opp is stored, per side, in each mode
  T3b  side 1 outside its range stores NULL (side 2 stays) and logs one
       "[GAME-POINTS] refused" line
  T3c  a body with no key (an older client's) stores NULL, NULL
  T3d  each of the six columns, dropped (a migration that omitted it): the
       report of its mode raises and stores no row; the column put back, the
       same mode stores again (the control that the drop was the cause)

Gate: LADDER_TEST_PG_DSN, with the ladder suite's fail-not-skip rule
(LADDER_TEST_PG_OPTOUT=1 waives it). A database job: one row at a time.
"""
import io
import os
import uuid

from sqlalchemy import text

import main  # noqa: E402
import schemas  # noqa: E402
import test_title_ladder_hooks_live as live  # noqa: E402
from test_title_ladder_hooks_live import opened  # noqa: E402,F401  (fixture)

harness = live.harness
P1, P2, P3, P4 = live.P1, live.P2, live.P3, live.P4
M441 = os.path.join(live.SQL_DIR, "441_game_points.sql")

# mode -> (table, side 1 column, side 2 column, side 1 rounds, side 2 rounds)
MODES = {
    "1v1": ("matches", "p1_game_points", "p2_game_points", 5, 2),
    "2v2": ("team_matches", "t1_game_points", "t2_game_points", 5, 1),
    "1v2": ("ovt_matches", "solo_game_points", "duo_game_points", 5, 2),
}


async def _migration_makes_the_columns(conn, schema):
    for table, c1, c2, _r1, _r2 in MODES.values():
        for col in (c1, c2):
            await conn.execute('ALTER TABLE "%s" DROP COLUMN IF EXISTS "%s"' % (table, col))
    six = [c for _t, c1, c2, _r1, _r2 in MODES.values() for c in (c1, c2)]
    have = await conn.fetchval(
        "SELECT count(*) FROM information_schema.columns WHERE table_schema = $1"
        " AND column_name = ANY($2::text[])", schema, six)
    assert have == 0, ("the six columns are still there before 441 runs", have)
    await conn.execute(io.open(M441, encoding="utf-8").read())


def _counter():
    n = [0]

    def nxt():
        n[0] += 1
        return n[0]
    return nxt


_NEXT = _counter()


async def _report(sm, ids, mode, values):
    """A fresh game of `mode` (its own room, and its own series for 2v2 and 1v2),
    side 1 winning at MODES' rounds, with each *_game_points key in `values`."""
    table, c1, c2, r1, r2 = MODES[mode]
    k = _NEXT()
    if mode == "1v1":
        room = "qp_gpts%02d_%06d" % (k, k)
        body = live._report_1v1(room, ranked=False).model_dump()
        body.update(values)
        return room, main.submit_match, schemas.MatchReport.model_validate(body)
    if mode == "2v2":
        base = "team_gpts%02d" % k
        sid = await live._team_series(sm, ids, base)
        room = "%s_%06d_r1" % (base, k)
        body = live._report_2v2(sid, room).model_dump()
        body.update(values)
        return room, main.submit_team_match, schemas.TeamMatchReport.model_validate(body)
    base = "ovt_gpts%02d" % k
    async with sm() as db:
        sid = (await db.execute(text(
            "INSERT INTO ovt_series (solo_id, duo_a_id, duo_b_id, status, photon_room_id, region)"
            " VALUES (:s, :a, :b, 'active', :r, 'eu') RETURNING id"),
            {"s": ids[P1], "a": ids[P2], "b": ids[P3], "r": base})).scalar_one()
        await db.commit()
    room = "%s_%06d_r1" % (base, k)
    body = dict(series_id=str(sid), solo=live._pd(P1).model_dump(), duo_a=live._pd(P2).model_dump(),
                duo_b=live._pd(P3).model_dump(), solo_rounds_won=r1, duo_rounds_won=r2, winner_side=1,
                photon_room_id=room, is_ranked=False, reported_by_steam_id=P1)
    body.update(values)
    return room, main.submit_ovt_match, schemas.OvtMatchReport.model_validate(body)


async def _ingest(sm, ids, mode, values):
    """(the stored row's two game-points values or None, the exception, the printed lines)."""
    table, c1, c2, _r1, _r2 = MODES[mode]
    room, fn, report = await _report(sm, ids, mode, values)
    _answer, exc, lines = await live._submit(sm, fn, report)
    row = None
    if exc is None:
        async with sm() as db:
            got = (await db.execute(text(
                'SELECT "%s" AS a, "%s" AS b FROM "%s" WHERE photon_room_id = :r' % (c1, c2, table)),
                {"r": room})).mappings().all()
        assert len(got) == 1, (mode, "rows for the room", len(got))
        row = (got[0]["a"], got[0]["b"])
    else:
        async with sm() as db:
            n = (await db.execute(text('SELECT count(*) FROM "%s" WHERE photon_room_id = :r' % table),
                                  {"r": room})).scalar_one()
        assert n == 0, (mode, "a refused report stored a row", n)
    return row, exc, lines


async def _scenario():
    out = {}
    async with live._case(_migration_makes_the_columns) as (schema, sm):
        ids = await live._seed(sm, wear={}, plain=(P1, P2, P3, P4))
        conn = await harness.connect_bound(live.DSN, schema)
        try:
            for mode, (table, c1, c2, r1, r2) in MODES.items():
                inside1, inside2 = 2 * r1 + 1 if r2 else 2 * r1, 2 * r2 + 1
                out[(mode, "a")] = await _ingest(sm, ids, mode, {c1: inside1, c2: inside2})
                out[(mode, "a-want")] = (inside1, inside2)
                out[(mode, "b")] = await _ingest(sm, ids, mode, {c1: 2 * r1 + r2 + 1, c2: inside2})
                out[(mode, "c")] = await _ingest(sm, ids, mode, {})
                for col in (c1, c2):
                    await conn.execute('ALTER TABLE "%s" DROP COLUMN "%s"' % (table, col))
                    out[(mode, "omit", col)] = await _ingest(sm, ids, mode, {c1: inside1, c2: inside2})
                    await conn.execute('ALTER TABLE "%s" ADD COLUMN "%s" SMALLINT' % (table, col))
                    out[(mode, "back", col)] = await _ingest(sm, ids, mode, {c1: inside1, c2: inside2})
        finally:
            await conn.close()
    return out


def test_pg_t3_the_ingest_paths_fill_the_columns_the_migration_makes(opened):
    live._require_live_pg()
    out = live._run(_scenario())
    for mode, (table, c1, c2, r1, r2) in MODES.items():
        row, exc, _l = out[(mode, "a")]
        assert exc is None and row == out[(mode, "a-want")], (mode, "T3a", row, exc)
        row, exc, lines = out[(mode, "b")]
        assert exc is None and row == (None, out[(mode, "a-want")][1]), (mode, "T3b", row, exc)
        assert sum(ln.count("[GAME-POINTS] refused") for ln in lines) == 1, (mode, "T3b log", lines)
        row, exc, _l = out[(mode, "c")]
        assert exc is None and row == (None, None), (mode, "T3c", row, exc)
        for col in (c1, c2):
            row, exc, _l = out[(mode, "omit", col)]
            assert exc is not None and row is None, (mode, "T3d: a dropped column did not fail the report", col, row)
            row, exc, _l = out[(mode, "back", col)]
            assert exc is None and row == out[(mode, "a-want")], (mode, "T3d control", col, row, exc)
