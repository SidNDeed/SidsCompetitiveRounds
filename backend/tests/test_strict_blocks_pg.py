"""The stricter block count and its presses against a real PostgreSQL: the
migration run twice and rolled back twice, and the three report routes storing
both numbers on the right player's row, beside an unchanged older count.

The kit, its DSN variable (LADDER_TEST_PG_DSN) and its rule (missing means a
failure, never a silent skip) are test_title_ladder_hooks_live.py's.
"""
import contextlib
import types
import uuid

import pytest

import main
import strict_blocks
import test_lifetime_both_seats_pg as both
import test_strict_blocks as tsb
import test_title_ladder_hooks_live as live
from test_title_ladder_hooks_live import opened  # noqa: F401  (fixture)

P1, P2 = live.P1, live.P2
FOUR = (P1, P2, live.P3, live.P4)
WANT = {(table, name) for table, names in tsb.COLUMNS_OF.items() for name in names}


# -- the migration ---------------------------------------------------------------------

SHAPE = """
    SELECT c.relname, a.attname, format_type(a.atttypid, a.atttypmod) AS kind, a.attnotnull, a.atthasdef
      FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
     WHERE c.relnamespace = to_regnamespace(current_schema()) AND c.relkind = 'r'
       AND a.attname LIKE '%blocks_strict%' AND NOT a.attisdropped
"""


@contextlib.asynccontextmanager
async def _throwaway():
    """Two connections on a schema of this test's own with the three tables of
    one column and one row each; dropped at the end."""
    schema = "strict_" + uuid.uuid4().hex[:10]
    opts = {"server_settings": {"search_path": schema}}
    first = await live._asyncpg.connect(live.DSN, **opts)
    second = await live._asyncpg.connect(live.DSN, **opts)
    try:
        await first.execute('CREATE SCHEMA "%s"' % schema)
        for table in tsb.TABLES:
            await first.execute("CREATE TABLE %s (id int PRIMARY KEY); INSERT INTO %s VALUES (1)" % (table, table))
        yield first, second
    finally:
        await second.close()
        await first.execute("ROLLBACK")
        await first.execute('DROP SCHEMA IF EXISTS "%s" CASCADE' % schema)
        await first.close()


async def _shape(conn):
    return {(r["relname"], r["attname"]): (r["kind"], r["attnotnull"], r["atthasdef"])
            for r in await conn.fetch(SHAPE)}


@contextlib.asynccontextmanager
async def _read_lock(conn):
    """What an ordinary read of the three tables holds."""
    async with conn.transaction():
        await conn.execute("LOCK TABLE %s IN ACCESS SHARE MODE" % ", ".join(tsb.TABLES))
        yield


def test_pg_the_migration_and_its_rollback_each_run_twice():
    """Forward twice, back twice, forward again. Each SECOND run goes through
    while another session reads the tables. Control: a FIRST run in that
    moment is refused by its lock_timeout and leaves the tables as they were."""
    live._require_live_pg()
    forward, back = tsb._sql("migration"), tsb._sql("rollback")
    refused = live._asyncpg.exceptions.LockNotAvailableError

    async def go():
        out = {}
        async with _throwaway() as (conn, other):
            async def nodes():
                return [await conn.fetchval("SELECT pg_relation_filenode($1::regclass)", t) for t in tsb.TABLES]
            async with _read_lock(other):
                with pytest.raises(refused):
                    await conn.execute(forward)
                await conn.execute("ROLLBACK")
            out["refused"] = await _shape(conn)
            before = await nodes()
            await conn.execute(forward)
            out["first"] = await _shape(conn)
            async with _read_lock(other):
                await conn.execute(forward)
            out["second"] = await _shape(conn)
            out["rewritten"] = before != await nodes()
            await conn.execute(back)
            out["back"] = await _shape(conn)
            async with _read_lock(other):
                await conn.execute(back)
            await conn.execute(forward)
            out["again"] = await _shape(conn)
            out["rows"] = [[tuple(r.values()) for r in await conn.fetch("SELECT * FROM %s" % t)] for t in tsb.TABLES]
        return out
    out = live._run(go())
    assert out["refused"] == {} and out["back"] == {}
    assert out["first"] == out["second"] == out["again"] == dict.fromkeys(WANT, ("integer", False, False))
    assert out["rewritten"] is False, "adding the columns rewrote a table"
    assert out["rows"] == [[(1, None, None, None, None)], [(1, None, None)], [(1, None, None)]]


def test_pg_a_run_that_stopped_half_way_is_finished_by_the_next():
    """The last table is read by another session: the first two are done and
    committed, the third is refused; a second run does the rest."""
    live._require_live_pg()

    async def go():
        async with _throwaway() as (conn, other):
            async with other.transaction():
                await other.execute("LOCK TABLE ffa_match_players IN ACCESS SHARE MODE")
                with pytest.raises(live._asyncpg.exceptions.LockNotAvailableError):
                    await conn.execute(tsb._sql("migration"))
                await conn.execute("ROLLBACK")
                half = set(await _shape(conn))
            await conn.execute(tsb._sql("migration"))
            return half, set(await _shape(conn))
    half, whole = live._run(go())
    assert half == {k for k in WANT if k[0] != "ffa_match_players"} and whole == WANT


@pytest.mark.parametrize("table, name", [("matches", "p2_blocks_strict"), ("team_match_telemetry", "blocks_strict"),
                                         ("ffa_match_players", "blocks_strict"), ("matches", "p1_blocks_strict_presses"),
                                         ("team_match_telemetry", "blocks_strict_presses"),
                                         ("ffa_match_players", "blocks_strict_presses")])
@pytest.mark.parametrize("column", ["TEXT", "INTEGER NOT NULL DEFAULT 0"])
def test_pg_a_column_of_another_shape_is_refused(table, name, column):
    live._require_live_pg()

    async def go():
        async with _throwaway() as (conn, _other):
            await conn.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, name, column))
            with pytest.raises(live._asyncpg.exceptions.RaiseError, match=table + " has the wrong shape"):
                await conn.execute(tsb._sql("migration"))
            await conn.execute("ROLLBACK")
    live._run(go())


# -- 1v1 -------------------------------------------------------------------------------

ONE_ROW = ("SELECT p1_blocks_strict, p2_blocks_strict, p1_blocks_strict_presses, p2_blocks_strict_presses, "
           "p1_blocks_successful, p2_blocks_successful, p1_rounds_won, p2_rounds_won "
           "FROM matches ORDER BY photon_room_id")


async def _send(bodies):
    async with live._case() as (schema, sm):
        await live._seed(sm, wear={}, plain=(P1, P2))
        async with live._app(schema) as client:
            for body in bodies:
                r = await client.post("/api/v1/matches", json=body, headers={"X-Mod-Version": both.NEW})
                assert (r.status_code, r.json()["series_status"]) == (200, "none"), r.text
        return await both._rows(schema, ONE_ROW), await both._totals(schema, (P1, P2))


def _check_1v1():
    """P1 reports every game: its own count and presses are P1's, and what P2's
    game published is P2's. Absent, bad and 0 are three different things:
    NULL, NULL and 0. A count above its presses and half a pair are stored as
    they came."""
    rows, totals = live._run(_send([
        both._body("qp_r227S_000001", **both.BOTH),
        both._body("qp_r227S_000002", **both.BOTH, local_blocks_strict=3, opp_blocks_strict=1,
                    local_blocks_strict_presses=7, opp_blocks_strict_presses=6),
        both._body("qp_r227S_000003", **both.BOTH, local_blocks_strict=-1, opp_blocks_strict=0,
                    local_blocks_strict_presses=0, opp_blocks_strict_presses=0),
        both._body("qp_r227S_000004", **both.BOTH, local_blocks_strict="x", opp_blocks_strict=1_000_001,
                    local_blocks_strict_presses=1_000_001, opp_blocks_strict_presses="4"),
        both._body("qp_r227S_000005", **both.BOTH, local_blocks_strict=5,
                    local_blocks_strict_presses=2, opp_blocks_strict_presses=4)]))
    older = (4, 2, 5, 2)
    assert rows == [pair + older for pair in ((None, None, None, None), (3, 1, 7, 6), (None, 0, 0, 0),
                                              (None, None, None, None), (5, None, 2, 4))], "wrong 1v1 rows"
    # five games of the older counts and nothing of the stricter ones
    assert totals == {P1: (200, 50, 30, 20), P2: (150, 60, 25, 10)}


def test_pg_a_1v1_row_holds_each_players_own_count(opened):
    live._require_live_pg()
    _check_1v1()


def test_pg_mutant_the_two_sides_swapped_is_caught(opened, monkeypatch):
    live._require_live_pg()
    mod = types.SimpleNamespace(
        BLKSTRICT_TAKEN=1, blkstrict_columns=lambda report, p1: strict_blocks.blkstrict_columns(report, not p1))
    monkeypatch.setattr(main, "_strict_blocks", mod)
    with pytest.raises(AssertionError, match="wrong 1v1 rows"):
        _check_1v1()


# -- a held report sent again across a deploy --------------------------------------------

async def _capture(bodies):
    """Each capture's word, then the held rows' room column: a report on file
    adds no row, another account of the room adds one without the room."""
    async with live._case() as (schema, sm):
        ids = await live._seed(sm, wear={}, plain=FOUR)
        lid, words = await live._ffa_lobby(sm, ids), []
        for body in bodies:
            async with sm() as db:
                words.append(await main._quarantine_report(
                    db, mode="ffa", reason="lobby_completed", status_code=409, payload=body, group_id=lid,
                    photon_room_id=tsb.ROOM, reporter_id=ids[P1], player_ids=[ids[s] for s in FOUR]))
        rooms = await both._rows(schema, "SELECT photon_room_id FROM match_report_quarantine ORDER BY created_at, id")
    return words, [r[0] for r in rooms]


def _copies():
    """One report as this build keeps it, the same one as a build without
    schemas.KeptReport would (the pair as null), and one with the two counts."""
    new = tsb._held("ffa")
    return new, tsb._with_nulls(new), tsb._held("ffa", blocks_strict=3, blocks_strict_presses=7)


@pytest.mark.parametrize("on_file", ["without", "null"])
def test_pg_a_held_report_sent_again_across_a_deploy_adds_no_row(opened, on_file):
    """The pair left out and the pair as null are one report, whichever is on
    file. A report with a count is another account; sent again, it is on file
    too."""
    live._require_live_pg()
    plain, null, counted = _copies()
    first, second = (plain, null) if on_file == "without" else (null, plain)
    words, rooms = live._run(_capture([first, second, counted, counted]))
    assert words == ["recorded", "already", "variant", "variant"], words
    assert rooms == [tsb.ROOM, None], rooms


def _the_comparison_as_it_was(monkeypatch):
    monkeypatch.setattr(main, "_quarantine_same_payload", tsb._same_mutant((tsb.RETURN, "return left == right")))


def test_pg_mutant_the_comparison_as_it_was_adds_a_row(opened, monkeypatch):
    live._require_live_pg()
    _the_comparison_as_it_was(monkeypatch)
    plain, null, _counted = _copies()
    words, rooms = live._run(_capture([plain, null]))
    assert words == ["recorded", "variant"] and rooms == [tsb.ROOM, None], (words, rooms)


def test_pg_the_build_before_finds_a_report_that_carries_no_count(opened, monkeypatch):
    """The older comparison on the copies of this build: today's client's
    report sent again adds no row. A copy with the counts is a second account."""
    live._require_live_pg()
    _the_comparison_as_it_was(monkeypatch)
    plain, _null, counted = _copies()
    words, rooms = live._run(_capture([plain, plain, counted]))
    assert words == ["recorded", "already", "variant"] and rooms == [tsb.ROOM, None], (words, rooms)


# -- 2v2 and FFA -------------------------------------------------------------------------

TELE = dict(bullets_fired=30, bullets_hit=12, blocks_activated=5, blocks_successful=4,
            keys_pressed=150, active_seconds=90.0, damage_dealt=300)
# each seat's part of the report, and what its row holds: the count and its presses
SEATS = ((dict(TELE, blocks_strict=3, blocks_strict_presses=7), (3, 7)),
         (dict(TELE, blocks_strict=2, blocks_strict_presses=0), (2, 0)),            # above its presses
         (dict(TELE), (None, None)), (dict(TELE, blocks_strict=0, blocks_strict_presses=1_000_001), (0, None)))


async def _stored(mode):
    """{steam id: (older count, stricter count, its presses)} after one game of the mode."""
    main._current_mod_version.set(both.NEW)
    async with live._case() as (schema, sm):
        ids = await live._seed(sm, wear={}, plain=FOUR)
        if mode == "2v2":
            sid = await live._team_series(sm, ids, "team_r227S")
            body = live._report_2v2(sid, "team_r227S_000001_r1").model_dump(mode="json")
            body.update({"%s_telemetry" % seat: dict(tele)
                         for seat, (tele, _want) in zip(("t1a", "t1b", "t2a", "t2b"), SEATS)})
            fn, report = main.submit_team_match, live.schemas.TeamMatchReport.model_validate(body)
            table = "team_match_telemetry"
        else:
            lid = await live._ffa_lobby(sm, ids)
            body = live._report_ffa(lid, "ffa_r227S_r1", live._ffa_game(), P1).model_dump(mode="json")
            for entry, (tele, _want) in zip(body["players"], SEATS):
                entry["telemetry"] = dict(tele)
            fn, report = main.submit_ffa_match, live.schemas.FfaMatchReport.model_validate(body)
            table = "ffa_match_players"
        answer, exc, lines = await live._submit(sm, fn, report)
        assert exc is None and answer is not None, (exc, lines)
        rows = await both._rows(schema, "SELECT p.steam_id, t.blocks_successful, t.blocks_strict, "
                                        "t.blocks_strict_presses FROM %s t "
                                        "JOIN players p ON p.id = t.player_id" % table)
        totals = await both._totals(schema, FOUR)
    assert totals == {steam: (0, 0, 0, 0) for steam in FOUR}
    return {r[0]: r[1:] for r in rows}


@pytest.mark.parametrize("mode", ["2v2", "FFA"])
def test_pg_every_seat_keeps_its_own_count(opened, mode):
    """A whole pair, a count above its presses, no pair, and a 0 beside a number
    above the bound, one seat each: every number is stored or NULL by itself,
    beside the older count of 4 on every row; the game counts either way."""
    live._require_live_pg()
    assert live._run(_stored(mode)) == {steam: (4,) + want for steam, (_tele, want) in zip(FOUR, SEATS)}
