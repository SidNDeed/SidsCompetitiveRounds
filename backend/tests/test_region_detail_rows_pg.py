"""PING-ONE-HOUR: migration 501 over the ffa_lobbies rows that stand.

Applies 501_region_detail_without_pings.sql to a private schema that holds one
row of each state (the DSN variable and the refusal without it are those of
test_migration_reruns), and reads every row back. A migrated row must equal
what the api writes today for the same pick, so the old form is written here as
it stood on the rows and the new one comes from main._region_projection.
"""

import contextlib
import json
import os
import sys
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import main  # noqa: E402
import test_migration_reruns as MR  # noqa: E402
from test_migration_reruns import _require_live_pg  # noqa: E402,F401  (autouse: fails without the DSN)

FILE = "501_region_detail_without_pings.sql"
MS_KEYS = ("sum", "sum_b", "sum_pick", "worst", "worst_b", "worst_pick", "max_regret", "cost_b", "cost_pick")

# One pick as region_pick explains it, ids and all.
RAW = {"baseline": "us", "n": 3, "sum_b": 263, "sum_pick": 167, "worst_b": 201, "worst_pick": 57,
       "gain": 1, "max_regret": 25, "tie": "lexical",
       "candidates": [{"region": "ussc", "sum": 167, "worst": 57, "gain": 1, "max_regret": 25, "admitted_by": "bounded"},
                      {"region": "eu", "sum": 311, "worst": 211, "gain": 0, "max_regret": 181, "admitted_by": None}],
       "seats": [{"id": "a", "state": "fresh", "cost_b": 31, "cost_pick": 55},
                 {"id": "b", "state": "fresh", "cost_b": 31, "cost_pick": 55},
                 {"id": "c", "state": "stale", "cost_b": 201, "cost_pick": 57}]}
SLOTS = {"a": 0, "b": 1, "c": 2}


def old_form(raw):
    """The row an api before this change stored for `raw`."""
    top = {k: raw[k] for k in ("baseline", "tie", "n", "sum_b", "sum_pick", "worst_b", "worst_pick", "gain", "max_regret")}
    return dict(top, v=1,
                seats=[{"slot": SLOTS[s["id"]], "state": s["state"], "cost_b": s["cost_b"], "cost_pick": s["cost_pick"]}
                       for s in raw["seats"]],
                candidates=[dict(c) for c in raw["candidates"]])


def new_form(raw):
    return main._region_projection("bounded", raw, SLOTS)[1]


QUORUM = dict(RAW, sum_b=None, sum_pick=None, worst_b=None, worst_pick=None, gain=None, max_regret=None, tie=None,
              candidates=[])
ERROR_1, ERROR_2 = {"v": 1, "error": True}, {"v": 2, "error": True}
_OLD = old_form(RAW)
# Left as they are and counted: contents no api wrote.
UNKNOWN = {
    "one key more": dict(_OLD, note="x"),
    "one key less": {k: v for k, v in _OLD.items() if k != "worst_b"},
    "a seat with another key": dict(_OLD, seats=_OLD["seats"][:2] + [dict(_OLD["seats"][2], ping=1)]),
    "a seat that is no object": dict(_OLD, seats=[7]),
    "a candidate with a key less": dict(_OLD, candidates=[{"region": "eu", "sum": 1}]),
    "seats that are no array": dict(_OLD, seats={"slot": 0}),
    "another version": dict(_OLD, v=3),
    "an array": [1, 2],
    "a number": 5,
}


@contextlib.asynccontextmanager
async def _stored(rows):
    """A private schema with `rows` {name: value or None} in it, in the order of
    their ids: (connection, schema, the file's notices)."""
    schema = "mpings_%s" % uuid.uuid4().hex[:10]
    conn = await MR.asyncpg.connect(MR.DSN)
    notices = []
    conn.add_log_listener(lambda _c, m: notices.append(m.message) if m.message.startswith("501") else None)
    try:
        await conn.execute('CREATE SCHEMA "%s"' % schema)
        await conn.execute('SET search_path TO "%s"' % schema)
        await conn.execute("CREATE TABLE ffa_lobbies (id SERIAL PRIMARY KEY, name TEXT UNIQUE,"
                           " region_why VARCHAR(16), region_detail JSONB)")
        for name, value in rows.items():
            await conn.execute("INSERT INTO ffa_lobbies (name, region_why, region_detail)"
                               " VALUES ($1, 'bounded', $2::text::jsonb)",
                               name, None if value is None else json.dumps(value))
        yield conn, schema, notices
    finally:
        try:
            await conn.execute("ROLLBACK")
            await conn.execute('DROP SCHEMA IF EXISTS "%s" CASCADE' % schema)
        finally:
            await conn.close()


async def _run_file(conn):
    """The file one top-level statement at a time, as the migrate wrapper's psql sends it: a statement in
    front of the file's BEGIN is then committed alone, which one execute of the whole text would hide."""
    for statement in MR._top_level_statements((MR.SQL_DIR / FILE).read_text(encoding="utf-8")):
        await conn.execute(statement)


async def _versions(conn):
    return {r["name"]: r["v"] for r in await conn.fetch("SELECT name, xmin::text AS v FROM ffa_lobbies")}


async def _values(conn):
    return {r["name"]: None if r["d"] is None else json.loads(r["d"])
            for r in await conn.fetch("SELECT name, region_detail::text AS d FROM ffa_lobbies WHERE region_why = 'bounded'")}


async def _apply(rows, times=1):
    """`rows` stored, the file applied `times` times; returns ({name: value},
    [{name: xmin} before the first run and after each run], notices)."""
    async with _stored(rows) as (conn, _schema, notices):
        versions = [await _versions(conn)]
        for _ in range(times):
            await _run_file(conn)
            versions.append(await _versions(conn))
        return await _values(conn), versions, notices


@contextlib.asynccontextmanager
async def _held(schema, name):
    """Another transaction holds the row, as a lobby's Start or a report does."""
    other = await MR.asyncpg.connect(MR.DSN)
    try:
        await other.execute('SET search_path TO "%s"' % schema)
        async with other.transaction():
            assert await other.fetchval("SELECT 1 FROM ffa_lobbies WHERE name = $1 FOR NO KEY UPDATE", name) == 1
            yield
    finally:
        await other.close()


def _keys(value):
    if isinstance(value, dict):
        return set(value) | set().union(*map(_keys, value.values())) if value else set()
    if isinstance(value, list):
        return set().union(*map(_keys, value)) if value else set()
    return set()


def test_a_row_of_the_old_form_becomes_what_the_api_writes_today():
    got, _versions, notices = MR._run(_apply({"full": old_form(RAW), "quorum": old_form(QUORUM)}))
    assert got == {"full": new_form(RAW), "quorum": new_form(QUORUM)}
    assert not _keys(got) & set(MS_KEYS), got
    assert _keys(old_form(RAW)) >= set(MS_KEYS), "control: the old form names every key this file takes away"
    assert "501: 2 rows in the new form, 0 in the error form, 0 of another shape left as they were" in notices, notices


def test_the_error_forms_a_new_row_and_null_are_not_written():
    rows = {"error 1": ERROR_1, "error 2": ERROR_2, "done": new_form(RAW), "null": None, "old": old_form(RAW)}
    got, versions, notices = MR._run(_apply(rows, times=2))
    assert got == dict(rows, old=new_form(RAW))
    others = [{name: v for name, v in seen.items() if name != "old"} for seen in versions]
    assert others[0] == others[1], "the first run wrote a row that is not of the old form"
    assert versions[0]["old"] != versions[1]["old"], "control: the first run writes the old row"
    assert versions[1] == versions[2], "the second run wrote a row"
    want = "501: 2 rows in the new form, 2 in the error form, 0 of another shape left as they were"
    assert notices == [want, want], notices


@pytest.mark.parametrize("name", sorted(UNKNOWN))
def test_a_row_of_another_shape_is_left_and_counted(name):
    got, _versions, notices = MR._run(_apply({name: UNKNOWN[name], "old": old_form(RAW)}))
    assert got == {name: UNKNOWN[name], "old": new_form(RAW)}
    assert notices == ["501: 1 rows in the new form, 0 in the error form, 1 of another shape left as they were"], notices


def test_an_old_row_held_elsewhere_fails_the_file_at_once_and_it_runs_after_the_release():
    """The message tells the two refusals apart: a wait that ends at
    lock_timeout has the same SQLSTATE and says "canceling statement"."""
    rows = {"before": old_form(RAW), "held": old_form(RAW), "behind": old_form(QUORUM)}

    async def body():
        async with _stored(rows) as (conn, schema, notices):
            stood = await _versions(conn)
            async with _held(schema, "held"):
                with pytest.raises(MR.asyncpg.exceptions.LockNotAvailableError, match="could not obtain lock on row"):
                    await _run_file(conn)
                await conn.execute("ROLLBACK")
                assert await _values(conn) == rows and await _versions(conn) == stood, "the failed run wrote a row"
                assert notices == []
            await _run_file(conn)
            return await _values(conn), notices

    got, notices = MR._run(body())
    assert got == {"before": new_form(RAW), "held": new_form(RAW), "behind": new_form(QUORUM)}
    assert notices == ["501: 3 rows in the new form, 0 in the error form, 0 of another shape left as they were"], notices


def test_a_held_row_the_file_does_not_write_is_no_hindrance():
    async def body():
        async with _stored({"new": new_form(RAW), "old": old_form(RAW)}) as (conn, schema, _notices):
            async with _held(schema, "new"):
                await _run_file(conn)
                return await _values(conn)

    assert MR._run(body()) == {"new": new_form(RAW), "old": new_form(RAW)}


def test_a_new_row_that_holds_a_removed_key_fails_the_file():
    rows = {"planted": dict(new_form(RAW), sum_b=263), "old": old_form(RAW)}

    async def body():
        async with _stored(rows) as (conn, _schema, notices):
            stood = await _versions(conn)
            with pytest.raises(MR.asyncpg.exceptions.RaiseError, match="1 rows of the new form hold a removed key"):
                await _run_file(conn)
            await conn.execute("ROLLBACK")
            assert await _values(conn) == rows and await _versions(conn) == stood, "the failed run wrote a row"
            assert notices == []

    MR._run(body())
