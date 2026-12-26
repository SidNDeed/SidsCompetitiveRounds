"""R-009 against a REAL PostgreSQL: migration 449 run twice and rolled back
twice, the intake writing the ten columns on the right side of `matches`, the
lifetime totals left alone, and the session report reading the values back.

The lab, its DSN (SESSION_REPORT_TEST_PG_DSN) and the rule that the database
must be a throwaway one on this machine are test_session_report_pg.py's; its
build replays every migration, 449 among them. This file seeds players and
games of its own.
"""
import asyncio
import contextlib
import json
import random
import re
import types
import uuid

import pytest

import aim_normal
import main
import seen_play
import test_seen_play as tsp
import test_session_report_pg as pg
from schemas import MatchReport
from soft_check_standin import SoftCheckStandIn

pytestmark = pg.pytestmark
lab = pg.lab                       # the module's lab, built once per migration set

OWN = {"local_bullets_fired": 70, "local_bullets_hit": 30, "local_blocks_activated": 8,
       "local_blocks_successful": 6}


# -- the migration ---------------------------------------------------------------------

SHAPE = """
    SELECT a.attname, format_type(a.atttypid, a.atttypmod) AS kind, a.attnotnull, a.atthasdef
      FROM pg_attribute a
     WHERE a.attrelid = to_regclass('matches') AND a.attname ~ '^p[12]_seen_' AND NOT a.attisdropped
"""


@contextlib.asynccontextmanager
async def _throwaway():
    """Two connections on a schema of this test's own that holds a `matches`
    of one column and one row; dropped at the end (the lab refuses to build
    beside another schema with tables)."""
    schema = "seen449_" + uuid.uuid4().hex[:8]
    opts = {"server_settings": {"search_path": schema}}
    first = await pg.asyncpg.connect(pg.PLAIN_DSN, **opts)
    second = await pg.asyncpg.connect(pg.PLAIN_DSN, **opts)
    try:
        await first.execute('CREATE SCHEMA "%s"; CREATE TABLE matches (id int PRIMARY KEY); '
                            'INSERT INTO matches VALUES (1)' % schema)
        yield first, second
    finally:
        await second.close()
        await first.execute("ROLLBACK")
        await first.execute('DROP SCHEMA IF EXISTS "%s" CASCADE' % schema)
        await first.close()


async def _shape(conn):
    return {r["attname"]: (r["kind"], r["attnotnull"], r["atthasdef"]) for r in await conn.fetch(SHAPE)}


WANT = {n: ("boolean" if n.endswith("_about") else "integer", False, False) for n in tsp.COLUMNS}


def test_the_migration_and_its_rollback_each_run_twice(lab):
    """Forward twice, back twice, forward again. Each SECOND run goes through
    while another session holds a read lock on `matches`: it takes none that
    conflicts. Control: a FIRST run in that moment is refused by its
    lock_timeout and leaves the table as it was."""
    forward, back = tsp._sql(""), tsp._sql("rollback_")

    async def _go():
        out = {}
        async with _throwaway() as (conn, other):
            @contextlib.asynccontextmanager
            async def read_lock():
                async with other.transaction():
                    # what a read takes; a SELECT * kept by the driver would be refused once the columns are there
                    await other.execute("LOCK TABLE matches IN ACCESS SHARE MODE")
                    yield
            async with read_lock():
                with pytest.raises(pg.asyncpg.exceptions.LockNotAvailableError):
                    await conn.execute(forward)
                await conn.execute("ROLLBACK")
            out["refused"] = await _shape(conn)
            node = await conn.fetchval("SELECT pg_relation_filenode('matches')")
            await conn.execute(forward)
            out["first"] = await _shape(conn)
            async with read_lock():
                await conn.execute(forward)
            out["second"] = await _shape(conn)
            out["rewritten"] = node != await conn.fetchval("SELECT pg_relation_filenode('matches')")
            await conn.execute(back)
            out["back"] = await _shape(conn)
            async with read_lock():
                await conn.execute(back)
            await conn.execute(forward)
            out["again"] = await _shape(conn)
            out["rows"] = [tuple(r.values()) for r in await conn.fetch("SELECT * FROM matches")]
        return out
    out = asyncio.run(_go())
    assert out["refused"] == {} and out["back"] == {}
    assert out["first"] == out["second"] == out["again"] == WANT
    assert out["rewritten"] is False, "adding the columns rewrote the table"
    assert out["rows"] == [(1,) + (None,) * 10]


def test_a_column_of_another_type_is_refused(lab):
    async def _go():
        async with _throwaway() as (conn, _other):
            await conn.execute("ALTER TABLE matches ADD COLUMN p2_seen_blocks_about INTEGER")
            with pytest.raises(pg.asyncpg.exceptions.RaiseError, match="449: .*p2_seen_blocks_about is integer"):
                await conn.execute(tsp._sql(""))
            await conn.execute("ROLLBACK")
            return await _shape(conn)
    assert set(asyncio.run(_go())) == {"p2_seen_blocks_about"}, "a refused run left columns behind"


# -- a report, the stored row, the totals and the answer ------------------------------------

@contextlib.asynccontextmanager
async def _session():
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool
    engine = create_async_engine(pg.ASYNC_DSN, poolclass=NullPool,
                                 connect_args={"server_settings": {"search_path": pg._LAB["schema"]}})
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            yield db
    finally:
        await engine.dispose()


@pytest.fixture
def played(lab, monkeypatch):
    """submit(reporter_is_p1, **extra) -> (match row, {steam: player row},
    reporter, other): one casual game of two fresh accounts, sent through the
    real route by the one who has the mod. `who=(reporter, other)`: a game of
    two accounts that have played. submit.answers: the route's answers;
    submit.unlocked: the two accounts' achievement keys after each game."""
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")
    soft_check = SoftCheckStandIn()            # named, so that test_ban_sweep_census can find what is patched in
    monkeypatch.setattr(main, "_check_steam_session", soft_check)

    def submit(reporter_is_p1, who=None, **extra):
        me, other = who or ("7656119%010d" % n for n in random.sample(range(10 ** 10), 2))
        p1, p2 = (me, other) if reporter_is_p1 else (other, me)
        room = "seen449%s_r1" % uuid.uuid4().hex[:12]
        submit.names = {me: "ME", other: "OTHER", room: "ROOM"}
        report = MatchReport(player1={"steam_id": p1, "display_name": "One"},
                             player2={"steam_id": p2, "display_name": "Two"},
                             p1_rounds_won=5, p2_rounds_won=2, photon_room_id=room, is_ranked=False,
                             reported_by_steam_id=me, match_duration=300, **OWN, **extra)
        request = types.SimpleNamespace(headers={"X-Mod-Version": "99.0.0"}, client=None,
                                        url="http://seen.test/", state=types.SimpleNamespace())

        async def _go():
            token = main._current_mod_version.set("99.0.0")     # past the floors of the lifetime totals
            try:
                async with _session() as db:
                    submit.answers.append((await main.submit_match(report, request, db)).model_dump(mode="json"))
            finally:
                main._current_mod_version.reset(token)
            conn = await pg.asyncpg.connect(pg.PLAIN_DSN, server_settings={"search_path": pg._LAB["schema"]})
            try:
                match = await conn.fetchrow("SELECT * FROM matches WHERE photon_room_id = $1", room)
                people = await conn.fetch("SELECT * FROM players WHERE steam_id = ANY($1::text[])", [me, other])
                submit.unlocked.append([tuple(r) for r in await conn.fetch(
                    "SELECT p.steam_id, a.achievement_key FROM player_achievements a JOIN players p ON p.id = a.player_id "
                    "WHERE p.steam_id = ANY($1::text[]) ORDER BY 1, 2", [me, other])])
            finally:
                await conn.close()
            return dict(match), {r["steam_id"]: dict(r) for r in people}, me, other
        return asyncio.run(_go())
    submit.answers, submit.unlocked = [], []
    return submit


def _seen_cols(match):
    return {k: v for k, v in match.items() if re.match(r"p[12]_seen_", k)}


@pytest.mark.parametrize("reporter_is_p1", (True, False))
def test_the_values_are_stored_on_the_other_side_and_feed_no_total(played, monkeypatch, reporter_is_p1):
    """The row has the five values on the side that did not report, whose own
    counters stay NULL; that player's lifetime counters stay empty while the
    reporter's take the reporter's own (the control); and the report answers
    them to the reporter as "seen"."""
    match, people, me, other = played(reporter_is_p1, **tsp.SENT)
    side, mine = ("p2", "p1") if reporter_is_p1 else ("p1", "p2")
    assert _seen_cols(match) == {**dict.fromkeys(tsp.COLUMNS), **{f"{side}_{k}": v for k, v in tsp.SENT.items()}}
    assert [match[f"{side}_{c}"] for c in tsp.COUNTS] == [None] * 4, "the player's own columns took a seen value"
    assert [match[f"{mine}_{c}"] for c in tsp.COUNTS] == list(OWN.values())
    assert [people[me][c] for c in tsp.COUNTS] == list(OWN.values())
    assert [people[other][c] or 0 for c in tsp.COUNTS] == [0] * 4, "a lifetime total took a seen value"

    async def _ok(request, steam_id, db):
        return steam_id == me
    monkeypatch.setattr(main, "_strict_steam_session_ok", _ok)
    (game,) = pg._report(me, match=str(match["id"]), stats="1")["games"]
    assert game["seen"] == [{"id": other, **tsp.PART}]
    assert not {"shots", "hits", "blocks", "blocks_ok"} & set((game.get("totals") or {}).get(other) or {})
    (plain,) = pg._report(me, match=str(match["id"]))["games"]
    assert "seen" not in plain


@pytest.mark.parametrize("extra", ({}, dict.fromkeys(tsp.FIELDS, 0)))
def test_a_report_that_says_nothing_stores_ten_nulls(played, extra):
    """An old client's report, and one whose four counts are 0."""
    match, _people, _me, _other = played(True, **extra)
    assert _seen_cols(match) == dict.fromkeys(tsp.COLUMNS)


def test_a_bad_value_is_dropped_and_the_game_is_recorded(played):
    """The report's result is stored; the bad value's column is NULL and the
    good one beside it is kept."""
    match, _people, _me, _other = played(True, seen_bullets_fired=-1, seen_bullets_hit=3, seen_blocks_about="x")
    assert (match["p1_rounds_won"], match["p2_rounds_won"]) == (5, 2)
    assert _seen_cols(match) == {**dict.fromkeys(tsp.COLUMNS), "p2_seen_bullets_hit": 3}


def test_opp_values_are_stored_as_before_beside_seen_ones(played):
    """An opponent with the mod: opp_* fills the player's own columns whatever
    seen_* says, and the report's rule then shows no seen part."""
    opp = {"opp_bullets_fired": 50, "opp_bullets_hit": 20, "opp_blocks_activated": 7, "opp_blocks_successful": 3}
    match, _people, _me, _other = played(True, **opp, **tsp.SENT)
    assert [match["p2_" + c] for c in tsp.COUNTS] == list(opp.values())
    assert seen_play.seenplay_of_row(match) == {}


# -- a released client, and what the values move ---------------------------------------------

BEFORE = types.SimpleNamespace(            # the three places in main.py as they were before the values came
    seenplay_columns=lambda report, reporter_is_p1: {}, seenplay_of_row=lambda row: {},
    seenplay_attach=lambda envelope, *a, **k: envelope)


def _plain(value, names):
    """A stored row or an answer as JSON text without what no two games
    share: the two accounts, the room, uuids and times."""
    out = json.dumps(value, default=str, sort_keys=True)
    for old, new in names.items():
        out = out.replace(old, new)
    out = re.sub(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", "U", out)
    return re.sub(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d[0-9.:+Z]*", "T", out)


def _told(played, monkeypatch, step=None, **extra):
    """One game of two fresh accounts, everything it left: the match row, the
    two players' rows, their achievements, the route's answer, and the
    session report with and without stats=1. `step`: main's seen_play."""
    with monkeypatch.context() as m:
        if step is not None:
            m.setattr(main, "_seen_play", step)
        match, people, me, other = played(True, **extra)

        async def _ok(request, steam_id, db):
            return steam_id == me
        m.setattr(main, "_strict_steam_session_ok", _ok)
        aim_normal._AN_CACHE.clear()
        names = dict(played.names)
        return {"match": {k: _plain(v, names) for k, v in match.items()},
                "me": {k: _plain(v, names) for k, v in people[me].items()},
                "other": {k: _plain(v, names) for k, v in people[other].items()},
                "unlocked": sorted(json.loads(_plain(played.unlocked[-1], names))),
                "answer": json.loads(_plain(played.answers[-1], names)),
                "report": json.loads(_plain(pg._report(me, match=str(match["id"])), names)),
                "stats": json.loads(_plain(pg._report(me, match=str(match["id"]), stats="1"), names))}


def _apart(one, two):
    """{part: the keys in which two games' leavings differ}"""
    return {part: sorted(k for k in set(one[part]) | set(two[part]) if one[part].get(k) != two[part].get(k))
            for part in ("match", "me", "other")} | {
            part: one[part] != two[part] for part in ("unlocked", "answer", "report", "stats")}


def test_a_released_clients_report_is_stored_and_answered_as_before(played, monkeypatch):
    """A report without the five values, by this build and by one without the
    three steps in main.py: every column of the match row and of both players'
    rows, the achievements, the route's answer and both forms of the session
    report are the same text. Control: two games of the old build differ in
    nothing either, so a difference would be the values' work."""
    old = _told(played, monkeypatch, step=BEFORE)
    nothing = {"match": [], "me": [], "other": [], "unlocked": False, "answer": False, "report": False, "stats": False}
    assert _apart(old, _told(played, monkeypatch, step=BEFORE)) == nothing, "the control: two old games differ"
    assert _apart(old, _told(played, monkeypatch)) == nothing, "a released client's report changed"


def test_the_values_move_the_ten_columns_and_the_seen_part_only(played, monkeypatch):
    """The same two games, one with the five values: of all that a report
    leaves, only the other side's seen columns and the report's seen part differ."""
    without, told = _told(played, monkeypatch), _told(played, monkeypatch, **tsp.SENT)
    assert told["stats"]["games"][0].pop("seen") == [{"id": "OTHER", **tsp.PART}]
    assert _apart(without, told) == {"match": sorted("p2_" + k for k in tsp.SENT), "me": [], "other": [],
                                     "unlocked": False, "answer": False, "report": False, "stats": False}


def test_a_seen_game_leaves_the_totals_an_earlier_game_gave(played):
    """The other player first played with the mod, so migration 479's totals
    hold that game's numbers. A later game that only this side counted leaves
    them as they are, while the reporter's grow (the control)."""
    opp = {"opp_bullets_fired": 50, "opp_bullets_hit": 20, "opp_blocks_activated": 7, "opp_blocks_successful": 3,
           "opp_damage_dealt": 400}
    _match, people, me, other = played(True, **opp)
    assert [people[other][c] for c in tsp.COUNTS] == [50, 20, 7, 3]
    _match, people, _me, _other = played(True, who=(me, other), **tsp.SENT)
    assert [people[other][c] for c in tsp.COUNTS] == [50, 20, 7, 3], "a lifetime total took a seen value"
    assert [people[me][c] for c in tsp.COUNTS] == [2 * v for v in OWN.values()]


# -- the /health word ------------------------------------------------------------------------

def test_the_health_word_sees_a_missing_column(lab):
    """`session_report` reads 1 on the migrated lab and 0 with one of the ten
    columns gone, so a box whose api came before migration 449 says so."""
    from sqlalchemy import text

    async def _go():
        async with _session() as db:
            whole = await main._session_report_probe(db)
            await db.execute(text("ALTER TABLE matches RENAME COLUMN p2_seen_blocks_about TO gone_449"))
            without = await main._session_report_probe(db)
            await db.rollback()
            return whole, without
    assert asyncio.run(_go()) == (1, 0)
