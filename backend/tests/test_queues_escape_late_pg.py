"""SERVER-LEAVE: "leave all queues" ends what the player held when the request
began, and never a place taken after that.

The real route over PostgreSQL. The join of the other request is put between
the route's clock and its DELETE by the session check, which runs there:

  a place taken in that time          stays, whether a lease stood before or not;
  the same, its transaction still     the DELETE waits for it, and the place
  open on the row                     stays after both have committed;
  a lease from before (control)       gone, and every mode can be joined;
  a second call (control)             200, nothing freed;
  a clock that cannot be read         503, as for a DELETE that fails.
"""
import asyncio
import os
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.normpath(os.path.join(HERE, "..", "api"))
for _p in (API, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from sqlalchemy import text  # noqa: E402

import main  # noqa: E402
from ban_sweep_pg_bounds import bounded_pg  # noqa: E402,F401  (autouse: every session bounded)
import test_ban_sweep_live as L  # noqa: E402
from test_ban_sweep_live import case, soft  # noqa: E402,F401  (fixtures)

PATH = "/api/v1/queues/escape"


async def _new_player(sm, lease=None):
    """A player, with a 1v1 lease granted ten minutes ago: "live" (still
    running), "over" (run out, its row still there) or None (no row)."""
    sid = L._sid()
    async with sm() as db:
        pid = await L._player(db, sid)
        if lease is not None:
            await db.execute(text(
                "INSERT INTO queue_leases (player_id, mode, group_id, generation, acquired_at, renewed_at, expires_at)"
                " VALUES (:p, 'ranked', NULL, :g, clock_timestamp() - make_interval(mins => 10),"
                " clock_timestamp() - make_interval(mins => 10),"
                " clock_timestamp() + make_interval(mins => CAST(:left AS integer)))"),
                {"p": pid, "g": uuid.uuid4(), "left": 5 if lease == "live" else -5})
        await db.commit()
    return sid, pid


async def _generation(sm, pid):
    async with sm() as db:
        return (await db.execute(text(
            "SELECT generation FROM queue_leases WHERE player_id = :p"), {"p": pid})).scalar()


async def _escape(sm, sid):
    async with sm() as db:
        return await main.queues_escape(L._req(PATH), steam_id=sid, db=db)


def _at_the_session_check(monkeypatch, step):
    real = main._check_steam_session

    async def check(*a, **kw):
        await real(*a, **kw)
        await step()
    monkeypatch.setattr(main, "_check_steam_session", check)


@pytest.mark.parametrize("before", (None, "over"))
def test_a_place_taken_after_the_request_began_stays(case, soft, monkeypatch, capsys, before):
    async def body(sm):
        sid, pid = await _new_player(sm, before)
        taken = []

        async def join():
            async with sm() as other:
                taken.append(await main._lease_acquire(other, pid, "ranked"))
                await other.commit()
        _at_the_session_check(monkeypatch, join)
        answer = await _escape(sm, sid)
        assert taken and taken[0], "the join was refused: nothing is shown"
        assert await _generation(sm, pid) == taken[0]
        assert answer == {"status": "ok", "freed": False}
    L._with_sm(case, body, "soft")
    assert "(lease_freed=False newer_lease_kept=True)" in capsys.readouterr().out


def test_a_place_whose_join_is_still_open_while_the_delete_waits_stays(case, soft, monkeypatch):
    async def body(sm):
        sid, pid = await _new_player(sm, "over")
        async with sm() as other:
            backend = (await other.execute(text("SELECT pg_backend_pid()"))).scalar_one()
            taken = []

            async def join():
                taken.append(await main._lease_acquire(other, pid, "ranked"))
            _at_the_session_check(monkeypatch, join)
            leaving = asyncio.ensure_future(_escape(sm, sid))
            try:
                waits = False
                for _ in range(100):
                    async with sm() as look:
                        waits = (await look.execute(text(
                            "SELECT EXISTS (SELECT 1 FROM pg_stat_activity"
                            " WHERE CAST(:b AS integer) = ANY(pg_blocking_pids(pid)))"),
                            {"b": backend})).scalar_one()
                    if waits or leaving.done():
                        break
                    await asyncio.sleep(0.05)
                assert taken and taken[0], "the join was refused: nothing is shown"
                assert waits, "the DELETE did not wait for the join: nothing is shown"
            finally:
                await other.commit()
                answer = await leaving
        assert await _generation(sm, pid) == taken[0]
        assert answer == {"status": "ok", "freed": False}
    L._with_sm(case, body, "soft")


@pytest.mark.parametrize("mode", ("ranked", "team", "ovt", "ffa"))
def test_control_a_lease_from_before_is_gone_and_the_mode_can_be_joined(case, soft, mode):
    async def body(sm):
        sid, pid = await _new_player(sm, "live")
        group = None if mode == "ranked" else uuid.uuid4()
        async with sm() as db:
            assert await main._lease_acquire(db, pid, mode, group) is False
            await db.rollback()
        assert await _escape(sm, sid) == {"status": "ok", "freed": True}
        assert await _generation(sm, pid) is None
        async with sm() as db:
            taken = await main._lease_acquire(db, pid, mode, group)
            await db.commit()
        assert taken and await _generation(sm, pid) == taken
    L._with_sm(case, body, "soft")


def test_control_a_second_call_frees_nothing_and_answers_ok(case, soft, capsys):
    async def body(sm):
        sid, _pid = await _new_player(sm, "live")
        return [await _escape(sm, sid) for _ in range(2)]
    assert L._with_sm(case, body, "soft") == [{"status": "ok", "freed": True}, {"status": "ok", "freed": False}]
    assert "newer_lease_kept" not in capsys.readouterr().out


def test_a_clock_that_cannot_be_read_asks_to_try_again(case, soft):
    class Broken:
        async def execute(self, *a, **kw):
            raise RuntimeError("no connection")

    async def go():
        with pytest.raises(HTTPException) as got:
            await main.queues_escape(L._req(PATH), steam_id=L._sid(), db=Broken())
        return got.value.status_code
    assert asyncio.run(go()) == 503
