"""The Ranked switch: of two requests of one client the newer one holds, in
whatever order the server carries them out (main._ranked_in_order).

Through the real handler, main.toggle_ranked, on PostgreSQL through inv_pg,
with the seams and the seeds of test_mdpl_gate_reread_b_pg.py. The two waiting
cases hold the player's row in a second session, so that both requests stand at
the row lock at once.
"""

import asyncio
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

from inv_pg import Req, case  # noqa: E402

import main  # noqa: E402
import schemas  # noqa: E402
from test_mdpl_gate_reread_b_pg import BOUND, _end, _seams, _sig  # noqa: E402
from test_mdpl_gate_reread_pg import _player  # noqa: E402

RUN, OTHER = "0a1b2c3d4e5f", "f5e4d3c2b1a0"
WAITING_SQL = ("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"
               " AND wait_event_type = 'Lock' AND query LIKE 'SELECT ranked_enabled FROM players%'")


def _press(p, enabled, order=None, order_sig=None):
    word = "true" if enabled else "false"
    kw = {}
    if order is not None:
        kw["order"] = order
        kw["order_sig"] = order_sig or _sig("toggle-ranked-order:%s:%s:%s" % (p.sid, word, order))
    return lambda db: main.toggle_ranked(
        steam_id=p.sid, request=Req(p.sid), enabled=enabled, sig=_sig("toggle-ranked:%s:%s" % (p.sid, word)),
        display_name=None, name_sig=None, db=db, **kw)


async def _setting(env, p):
    return await env.conn.fetchval("SELECT ranked_enabled FROM players WHERE id = $1", p.id)


async def _seeded(env, tmp_path, n, stored):
    _seams(env, tmp_path)
    env.mp.setattr(main, "_ranked_orders", {})
    p = await _player(env, n, "Order P %d" % n)
    await env.conn.execute("UPDATE players SET ranked_enabled = $2 WHERE id = $1", p.id, stored)
    return p


def _holds(p, setting):
    return {"steam_id": p.sid, "ranked_enabled": setting}


def test_an_older_request_of_the_same_run_changes_nothing(monkeypatch, tmp_path):
    """The newer request took OFF; the older one arrives after it, answers what
    is stored and stores nothing. The newest request sent again is taken."""
    async def body(env):
        p = await _seeded(env, tmp_path, 210, True)
        assert (await env.ok(_press(p, False, RUN + ":8"))).body == _holds(p, False)
        assert (await env.ok(_press(p, True, RUN + ":7"))).body == _holds(p, False)
        assert await _setting(env, p) is False
        assert (await env.ok(_press(p, False, RUN + ":8"))).body == _holds(p, False)
        assert (await env.ok(_press(p, True, RUN + ":10"))).body == _holds(p, True), "10 is above 8 as a number"
        assert await _setting(env, p) is True
    case(monkeypatch, body, prefix="rkord")


@pytest.mark.parametrize("order, order_sig", [
    (None, None),                      # every client before this parameter
    (OTHER + ":1", None),              # the client was started again, or a second PC
    (RUN + ":7", "0" * 64),            # not signed for this order
    (RUN, None), (RUN + ":0", None), (RUN + ":-1", None), ("xyz:7", None), (RUN + ":7:7", None),
])
def test_without_a_comparable_order_the_later_arrival_holds(monkeypatch, tmp_path, order, order_sig):
    async def body(env):
        p = await _seeded(env, tmp_path, 220, True)
        await env.ok(_press(p, False, RUN + ":8"))
        assert (await env.ok(_press(p, True, order, order_sig))).body == _holds(p, True), order
        assert await _setting(env, p) is True
    case(monkeypatch, body, prefix="rkord")


async def _standing(env, n, waits):
    """Returns when `n` sessions stand at a lock in a statement `waits` counts."""
    for _ in range(200):
        if await env.conn.fetchval(waits) >= n:
            return
        await asyncio.sleep(0.05)
    raise AssertionError("request %d does not wait at the row lock" % n)


async def _both_wait(env, p, first, second, waits=WAITING_SQL):
    """`first`, then `second`, both standing at P's row lock; then the lock goes."""
    side = await env.side()
    await side.execute("BEGIN")
    await side.execute("SELECT 1 FROM players WHERE id = $1 FOR NO KEY UPDATE", p.id)
    tasks = []
    try:
        try:
            for n, call in enumerate((first, second), 1):
                tasks.append(asyncio.create_task(env.call(call)))
                await _standing(env, n, waits)
        finally:
            await side.execute("ROLLBACK")
        return [await asyncio.wait_for(t, BOUND) for t in tasks]
    finally:
        await _end(*tasks)


def test_of_two_waiting_requests_the_newer_holds_when_it_goes_second(monkeypatch, tmp_path):
    """Stored OFF, then ON (1) and OFF (2) wait. Both read OFF before the wait;
    the second must still store its OFF over the ON of the first."""
    async def body(env):
        p = await _seeded(env, tmp_path, 230, False)
        a, b = await _both_wait(env, p, _press(p, True, RUN + ":1"), _press(p, False, RUN + ":2"))
        assert (a.body, b.body) == (_holds(p, True), _holds(p, False)), (a, b)
        assert await _setting(env, p) is False
    case(monkeypatch, body, prefix="rkord")


def test_of_two_waiting_requests_the_newer_holds_when_it_goes_first(monkeypatch, tmp_path):
    async def body(env):
        p = await _seeded(env, tmp_path, 240, True)
        a, b = await _both_wait(env, p, _press(p, False, RUN + ":2"), _press(p, True, RUN + ":1"))
        assert (a.body, b.body) == (_holds(p, False), _holds(p, False)), (a, b)
        assert await _setting(env, p) is False
    case(monkeypatch, body, prefix="rkord")


def test_the_kept_orders_are_bounded(monkeypatch, tmp_path):
    """The oldest account leaves; one that pressed again is not the oldest."""
    async def body(env):
        p = await _seeded(env, tmp_path, 250, True)
        q = await _player(env, 251, "Order Q")
        r = await _player(env, 252, "Order R")
        env.mp.setattr(main, "_RANKED_ORDERS_MAX", 2)
        for who, order in ((p, ":1"), (q, ":1"), (p, ":2"), (r, ":1")):
            await env.ok(_press(who, False, RUN + order))
        assert main._ranked_orders == {p.sid: {RUN: 2}, r.sid: {RUN: 1}}
        for n in range(4):
            await env.ok(_press(p, False, "%08x:1" % n))
        assert main._ranked_orders[p.sid] == {"%08x" % n: 1 for n in (1, 2, 3)}, "three runs of one account"
    case(monkeypatch, body, prefix="rkord")


def test_an_older_request_of_the_run_before_a_restart_changes_nothing(monkeypatch, tmp_path):
    async def body(env):
        p = await _seeded(env, tmp_path, 260, True)
        await env.ok(_press(p, False, RUN + ":2"))
        await env.ok(_press(p, False, OTHER + ":1"))
        assert (await env.ok(_press(p, True, RUN + ":1"))).body == _holds(p, False)
        assert await _setting(env, p) is False
    case(monkeypatch, body, prefix="rkord")


# -- a first contact beside the switch: the players row first, then player_items -------------------

HELD_SQL = ("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"
            " AND wait_event_type = 'Lock' AND query LIKE '%players%'")
TITLE_SQL = ("INSERT INTO player_items (player_id, item_id, purchase_price, royalty_paid, royalty_rate_pct,"
             " royalty_resolved) VALUES ($1, $2, 0, 0, 0, TRUE) ON CONFLICT (player_id, item_id) DO NOTHING")


def _bug_report(p):
    """A bug report without a log: it reads its player and changes nothing on
    the row before _mark_mod_seen, so no earlier flush takes the row for it."""
    req = schemas.BugReportRequest(steam_id=p.sid, description="first contact beside the switch")
    return lambda db: main.submit_bug_report(req=req, request=Req(p.sid), db=db)


async def _first_contact(env, tmp_path, n):
    """A player no client was seen of, and the rank title's id."""
    p = await _seeded(env, tmp_path, n, True)
    await env.conn.execute("UPDATE players SET mod_seen_at = NULL, active_title_id = NULL WHERE id = $1", p.id)
    find = "SELECT id FROM shop_items WHERE sku = $1"
    if await env.conn.fetchval(find, main.TITLE_RANK_SKU) is None:
        await env.conn.execute(
            "INSERT INTO shop_items (sku, kind, name, description, price, rarity, catalog_ready)"
            " VALUES ($1, 'title', 'Current Rank', 'd', 0, 'rare', TRUE)", main.TITLE_RANK_SKU)
    return p, await env.conn.fetchval(find, main.TITLE_RANK_SKU)


async def _seen(env, p):
    return tuple(await env.conn.fetchrow(
        "SELECT mod_seen_at, active_title_id,"
        " (SELECT count(*) FROM player_items i WHERE i.player_id = p.id)"
        "  FROM players p WHERE p.id = $1", p.id))


def test_a_first_contact_and_the_switch_do_not_wait_for_each_other(monkeypatch, tmp_path, capsys):
    """Both are the player's first contact and wait at the players row, the
    switch in front. With the title's row stored before the players row, the
    switch then waits for the report's title and the report for the switch's
    row, until PostgreSQL ends one of the two: the report fails, or the
    switch's title step does, which only prints."""
    async def body(env):
        p, title = await _first_contact(env, tmp_path, 270)
        a, b = await _both_wait(env, p, _press(p, False, RUN + ":1"), _bug_report(p), HELD_SQL)
        out = capsys.readouterr().out
        assert "mark_mod_seen failed" not in out, out
        assert a.body == _holds(p, False) and b.status == 200, (a, b)
        seen_at, active, items = await _seen(env, p)
        assert seen_at is not None and (active, items) == (title, 1)
        assert await _setting(env, p) is False
    case(monkeypatch, body, prefix="rkord")


def test_a_first_contact_waits_for_the_players_row_without_the_title(monkeypatch, tmp_path):
    """The report waits at the players row; the session that holds the row can
    store the title at once (the limit below is shorter than PostgreSQL's
    deadlock time), marks the player seen and leaves the title off. The report
    reads both again behind the wait and changes neither."""
    async def body(env):
        p, title = await _first_contact(env, tmp_path, 280)
        side = await env.side()
        await side.execute("BEGIN")
        await side.execute("SELECT 1 FROM players WHERE id = $1 FOR NO KEY UPDATE", p.id)
        task = asyncio.create_task(env.call(_bug_report(p)))
        try:
            try:
                await _standing(env, 1, HELD_SQL)
                await side.execute("SET LOCAL lock_timeout = '500ms'")
                await side.execute(TITLE_SQL, p.id, title)
                await side.execute("UPDATE players SET mod_seen_at = '2026-01-02 03:04:05+00' WHERE id = $1", p.id)
                await side.execute("COMMIT")
            finally:
                if side.is_in_transaction():
                    await side.execute("ROLLBACK")
            before = await _seen(env, p)
            assert before[1:] == (None, 1), before
            assert (await asyncio.wait_for(task, BOUND)).status == 200
            assert await _seen(env, p) == before
        finally:
            await _end(task)
    case(monkeypatch, body, prefix="rkord")


def test_a_player_already_seen_is_not_locked(monkeypatch, tmp_path):
    """The report of a player seen before goes through while the row is held."""
    async def body(env):
        p, title = await _first_contact(env, tmp_path, 290)
        await env.conn.execute("UPDATE players SET mod_seen_at = now() WHERE id = $1", p.id)
        await env.conn.execute(TITLE_SQL, p.id, title)
        side = await env.side()
        await side.execute("BEGIN")
        await side.execute("SELECT 1 FROM players WHERE id = $1 FOR NO KEY UPDATE", p.id)
        task = asyncio.create_task(env.call(_bug_report(p)))
        try:
            try:
                done, _ = await asyncio.wait({task}, timeout=10)
            finally:
                await side.execute("ROLLBACK")
            assert done, "the report of a player already seen waited for the players row"
            assert task.result().status == 200
        finally:
            await _end(task)
    case(monkeypatch, body, prefix="rkord")
