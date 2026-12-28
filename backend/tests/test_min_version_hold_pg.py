"""MINVER-HOLD: the row `min_mod_version_hold_until` of runtime_settings holds
the loop that raises the lowest allowed client version.

The real loop runs over PostgreSQL in a world where its rule asks for a raise:
ten players on the newest version, nobody on an older one. Only its sleep is
replaced, to count the passes and to end it.

  a time still to come     nothing raised, one log line for each value;
  no row, an empty value,
  a time that has passed   raised, as before the row existed (controls);
  not a time               nothing raised, one warning for each value;
  a hold that ends         the next pass raises;
  the stored floor         restored while the raise is held;
  migration 507's time     a hold until 6 Jan 2027, 08:00 UTC, by the loop's own
                           reader.

The note of a raise goes to one fixed account, and only while that account is a
living player (LETTER-GONE-1): the raise itself does not ask.
"""
import asyncio
import inspect
import os
import re
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.normpath(os.path.join(HERE, "..", "api"))
for _p in (API, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pytest  # noqa: E402
from sqlalchemy import text  # noqa: E402

import database  # noqa: E402
import main  # noqa: E402
from ban_sweep_pg_bounds import bounded_pg  # noqa: E402,F401  (autouse: every session bounded)
import test_ban_sweep_live as L  # noqa: E402
from test_ban_sweep_live import case  # noqa: E402,F401  (fixture)

OLD, NEWEST = "1.38.7", "1.41.0"
KEY = "min_mod_version_hold_until"
SECONDS_BETWEEN_PASSES = 60


class _Ended(BaseException):
    """The loop's sleep after its last pass; no handler of the loop takes it."""


def _at(hours, zone=0):
    """The instant `hours` from now, written in the offset `zone`."""
    t = datetime.now(timezone.utc) + timedelta(hours=hours)
    return t.astimezone(timezone(timedelta(hours=zone))).isoformat()


async def _set_row(sm, key, value):
    async with sm() as db:
        await db.execute(text("DELETE FROM runtime_settings WHERE key = :k"), {"k": key})
        if value is not None:
            await db.execute(text("INSERT INTO runtime_settings (key, value) VALUES (:k, :v)"),
                             {"k": key, "v": value})
        await db.commit()


def _noted():
    """The account the loop writes its note to, read in the loop."""
    return re.search(r'"sid": "(\d{17})"', inspect.getsource(main.min_version_autoraise_loop)).group(1)


def _run(schema, monkeypatch, capsys, holds, stored=None, noted_deleted=False):
    """One pass of the loop for each of `holds`, the row's value at that pass
    (None: no row). Answers (the floor after each pass, the stored floor, the
    raise notes written, the log lines that name the hold). The noted account
    is a player; with noted_deleted its row says deleted."""
    monkeypatch.setattr(main, "LATEST_MOD_VERSION", NEWEST)
    monkeypatch.setattr(main, "MIN_MOD_VERSION", OLD)
    monkeypatch.setattr(main, "MIN_MOD_VERSION_EFFECTIVE", OLD)
    floors = []

    async def body(sm):
        async with sm() as db:
            await db.execute(text("DELETE FROM pending_dms"))
            await db.execute(text("UPDATE players SET mod_version = NULL"))
            for _ in range(10):
                await L._player(db, L._sid(), mod_version=NEWEST)
            if not (await db.execute(text("SELECT 1 FROM players WHERE steam_id = :s"), {"s": _noted()})).scalar():
                await L._player(db, _noted())
            await db.execute(text("UPDATE players SET deleted_at = CASE WHEN CAST(:gone AS boolean) THEN NOW() END"
                                  " WHERE steam_id = :s"), {"s": _noted(), "gone": noted_deleted})
            await db.execute(text("UPDATE players SET last_seen = NOW()"))
            await db.commit()
        await _set_row(sm, "min_mod_version", stored)
        await _set_row(sm, KEY, holds[0])
        monkeypatch.setattr(database, "async_session", sm)
        real_sleep = asyncio.sleep

        async def sleep(seconds, *a, **kw):
            if seconds != SECONDS_BETWEEN_PASSES:
                return await real_sleep(seconds, *a, **kw)
            floors.append(main.MIN_MOD_VERSION_EFFECTIVE)
            if len(floors) == len(holds):
                raise _Ended()
            await _set_row(sm, KEY, holds[len(floors)])

        monkeypatch.setattr(asyncio, "sleep", sleep)
        try:
            await main.min_version_autoraise_loop()
        except _Ended:
            pass
        finally:
            monkeypatch.setattr(asyncio, "sleep", real_sleep)
        async with sm() as db:
            return ((await db.execute(text(
                "SELECT value FROM runtime_settings WHERE key = 'min_mod_version'"))).scalar(),
                (await db.execute(text("SELECT count(*) FROM pending_dms"))).scalar())

    capsys.readouterr()
    stored_after, notes = L._with_sm(schema, body)
    log = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("[MINVER]")]
    assert not [ln for ln in log if "sweep error" in ln or "restore skipped" in ln], log
    return floors, stored_after, notes, [ln for ln in log if "hold" in ln]


# A time to come is judged as an instant: written eleven hours behind UTC, its
# clock face lies in the past.
@pytest.mark.parametrize("zone", (0, -11))
def test_a_time_to_come_raises_nothing_and_says_so_once(case, monkeypatch, capsys, zone):
    until = _at(2, zone)
    floors, stored, notes, lines = _run(case, monkeypatch, capsys, [until] * 3)
    assert (floors, stored, notes) == ([OLD] * 3, None, 0)
    assert len(lines) == 1 and until in lines[0] and "WARNING" not in lines[0], lines


def test_another_time_to_come_is_said_too(case, monkeypatch, capsys):
    first, second = _at(2), _at(3)
    floors, stored, notes, lines = _run(case, monkeypatch, capsys, [first, first, second, second])
    assert (floors, stored, notes) == ([OLD] * 4, None, 0)
    assert len(lines) == 2 and first in lines[0] and second in lines[1], lines


@pytest.mark.parametrize("value", (None, "", "  "), ids=("no_row", "empty", "blank"))
def test_control_without_a_time_the_floor_is_raised(case, monkeypatch, capsys, value):
    assert _run(case, monkeypatch, capsys, [value]) == ([NEWEST], NEWEST, 1, [])


def test_a_noted_account_that_is_deleted_gets_no_note_and_the_floor_is_raised(case, monkeypatch, capsys):
    assert _run(case, monkeypatch, capsys, [None], noted_deleted=True) == ([NEWEST], NEWEST, 0, [])


# Written eleven hours ahead of UTC, the clock face of a passed time lies ahead.
@pytest.mark.parametrize("zone", (0, 11))
def test_control_after_a_time_that_has_passed_the_floor_is_raised(case, monkeypatch, capsys, zone):
    assert _run(case, monkeypatch, capsys, [_at(-2, zone)]) == ([NEWEST], NEWEST, 1, [])


# The last is a time that has passed in every zone, written without its offset.
@pytest.mark.parametrize("value", ("tomorrow", "1", "2020-01-01T08:00:00"))
def test_a_value_that_is_no_time_raises_nothing_and_warns_once(case, monkeypatch, capsys, value):
    floors, stored, notes, lines = _run(case, monkeypatch, capsys, [value] * 3)
    assert (floors, stored, notes) == ([OLD] * 3, None, 0)
    assert len(lines) == 1 and "WARNING" in lines[0] and repr(value) in lines[0], lines


def test_when_the_hold_ends_the_next_pass_raises(case, monkeypatch, capsys):
    floors, stored, notes, lines = _run(case, monkeypatch, capsys, [_at(2), _at(-1)])
    assert (floors, stored, notes) == ([OLD, NEWEST], NEWEST, 1) and len(lines) == 1, (floors, lines)


def test_the_stored_floor_is_restored_while_the_raise_is_held(case, monkeypatch, capsys):
    floors, stored, notes, _lines = _run(case, monkeypatch, capsys, [_at(2)], stored="1.40.3")
    assert (floors, stored, notes) == (["1.40.3"], "1.40.3", 0)


def test_507s_time_is_read_as_a_hold_until_the_sixth_of_january():
    """The one time migration 507 writes and checks for, given to the loop's own
    reader at fixed instants, so the case does not end with the hold: held an
    hour after the ship was planned and a second before the end, not held from
    the end on. A time without its offset is "unreadable" at every one."""
    path = os.path.join(API, "..", "sql", "507_min_version_hold.sql")
    with open(path, encoding="utf-8") as fh:
        body = re.sub(r"--[^\n]*", " ", fh.read())
    times = re.findall(r"'(\d{4}-\d\d-\d\d[^']*)'", body)
    assert body.count("'%s'" % KEY) == 2 and len(times) == 2 and len(set(times)) == 1, times
    end = datetime(2027, 1, 6, 8, tzinfo=timezone.utc)
    instants = (datetime(2026, 12, 23, 19, tzinfo=timezone.utc), end - timedelta(seconds=1), end)
    assert [main._min_version_hold(times[0], now) for now in instants] == ["until", "until", None], times
