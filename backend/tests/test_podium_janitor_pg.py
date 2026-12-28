"""The podium titles are given and taken back by the janitor, and by no read.

A list or a profile that is only read asks for the podium and keeps it for
60 s; before this change the same look also wrote: it granted the title to
the top 3 and took it from everyone else. Now main._podium_janitor_step does
that on every pass, for the 1v1, 2v2 and FFA boards, and the 1v1 series award
(main._podium_map_for_award) does it for 1v1 when its own look read the
database again, as before.

The first part needs no database. The cases that take `monkeypatch` and call
inv_pg.case run on one filled schema each: CF_TEST_PG_DSN names the database;
unset, they fail. "control" in a docstring: green on the code before the
change too."""

import ast
import asyncio
import contextlib
import inspect
import os
import sys
import time

import pytest
from fastapi import HTTPException
from sqlalchemy import text

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import database  # noqa: E402
import inv_pg  # noqa: E402
import main  # noqa: E402

SKUS = (main.TITLE_PODIUM_SKU, main.TITLE_PODIUM_2V2_SKU, main.TITLE_PODIUM_FFA_SKU)
CACHES = ("_podium_cache", "_podium_2v2_cache", "_podium_ffa_cache")


@pytest.fixture
def cold(monkeypatch):
    """Three empty copies of this test's own, in an api that may write."""
    for name in CACHES:
        copy = {"at": 0.0, "ok": False, "ids": [], "map": {}}
        if name == "_podium_cache":
            copy["refresh_failed"] = False
        monkeypatch.setattr(main, name, copy)
    monkeypatch.setattr(main, "IS_REPLICA", False)


# == without a database =======================================================

class _Rows:
    def __init__(self, ids):
        self.ids = ids

    def scalars(self):
        return self

    def all(self):
        return list(self.ids)

    def scalar(self):
        return "0"

    def scalar_one(self):
        return True


class _Db:
    """A session that answers every podium read with `ids`, or fails a read
    whose text holds `fail`."""

    def __init__(self, ids=("a", "b", "c"), fail=None):
        self.ids, self.fail, self.sent, self.ended = ids, fail, [], 0

    @contextlib.asynccontextmanager
    async def begin_nested(self):
        yield

    async def execute(self, clause, params=None):
        self.sent.append(str(clause))
        if self.fail and self.fail in str(clause):
            raise RuntimeError("the read failed")
        return _Rows(self.ids)

    async def rollback(self):
        self.ended += 1


class _Opened:
    """Stands for database.async_session: counts, and opens nothing."""

    def __init__(self):
        self.n = 0

    def __call__(self):
        self.n += 1
        raise RuntimeError("no second session in this test")


def test_a_look_at_a_cold_podium_opens_no_session_of_its_own(cold, monkeypatch):
    """Red before the change: each of the three cold copies opened one."""
    opened = _Opened()
    monkeypatch.setattr(database, "async_session", opened)
    maps = asyncio.run(main._podium_maps_for(_Db(), SKUS))
    assert maps == ({"a": 1, "b": 2, "c": 3},) * 3
    assert opened.n == 0


def test_the_ladder_boards_warm_up_writes_nothing(cold, monkeypatch):
    opened = _Opened()
    monkeypatch.setattr(database, "async_session", opened)
    asyncio.run(main.warm_mode_podium_maps(_Db()))
    assert main._podium_2v2_cache["ok"] and main._podium_ffa_cache["ok"]
    assert opened.n == 0


def test_the_award_still_writes_the_title_when_its_look_read_again(cold, monkeypatch):
    """control: cold it writes once, warm it writes nothing, and a write that
    fails takes nothing from the award."""
    given = []

    async def grant(ids):
        given.append(list(ids))
        raise RuntimeError("the shop write failed")
    monkeypatch.setattr(main, "_grant_podium_titles", grant)
    db = _Db()
    want = {"a": 1, "b": 2, "c": 3}
    assert asyncio.run(main._podium_map_for_award(db)) == want
    assert given == [["a", "b", "c"]]
    assert asyncio.run(main._podium_map_for_award(db)) == want
    assert given == [["a", "b", "c"]] and sum("glicko_ratings" in s for s in db.sent) == 1


def test_a_failed_look_says_nothing_about_a_copy_another_read_made_meanwhile(cold):
    """Red before the change: the copy the janitor had just filled was marked as
    one whose refresh failed, and for 60 s each award was refused."""
    main._podium_cache.update(at=time.monotonic() - 100, ok=True, ids=["old"], map={"old": 1})

    class Overtaken(_Db):
        async def execute(self, clause, params=None):
            main._podium_cache.update(at=time.monotonic(), ids=["new"], map={"new": 1}, refresh_failed=False)
            raise RuntimeError("the read failed")
    assert asyncio.run(main._podium_player_ids(Overtaken())) == ["new"]
    assert main._podium_cache["refresh_failed"] is False
    award = _Db()
    assert asyncio.run(main._podium_map_for_award(award)) == {"new": 1}
    assert award.sent == []
    # control: a copy nobody replaced is still marked, and the award refuses it
    main._podium_cache["at"] = time.monotonic() - 100
    assert asyncio.run(main._podium_player_ids(_Db(fail="SELECT"))) == ["new"]
    assert main._podium_cache["refresh_failed"] is True


@pytest.mark.parametrize("age, paid", [(30, True), (61, False)])
def test_the_award_refuses_a_copy_another_read_made_when_that_one_is_too_old_itself(cold, monkeypatch, age, paid):
    """The award's own read fails late: another read filled the copy meanwhile,
    `age` seconds before. Red before the change at 61: the winner was paid from it."""
    async def grant(ids):
        return None
    monkeypatch.setattr(main, "_grant_podium_titles", grant)
    main._podium_cache.update(at=time.monotonic() - 200, ok=True, ids=["old"], map={"old": 1})

    class Late(_Db):
        async def execute(self, clause, params=None):
            main._podium_cache.update(at=time.monotonic() - age, ids=["new"], map={"new": 1}, refresh_failed=False)
            raise RuntimeError("the read failed")
    if paid:
        assert asyncio.run(main._podium_map_for_award(Late())) == {"new": 1}
        return
    with pytest.raises(HTTPException) as refused:
        asyncio.run(main._podium_map_for_award(Late()))
    assert (refused.value.status_code, refused.value.detail) == (503, "podium_unavailable")


@pytest.mark.parametrize("age, paid", [(30, True), (61, False)])
def test_the_1v2_award_refuses_a_copy_another_look_made_when_that_one_is_too_old_itself(monkeypatch, age, paid):
    """The 1v2 twin of the test above. Red before the change at 61."""
    monkeypatch.setattr(main, "_ovt_podium_cache",
                        {"at": time.monotonic() - 200, "ok": True, "ids": ["old"], "refresh_failed": False})

    class Late(_Db):
        async def execute(self, clause, params=None):
            main._ovt_podium_cache.update(at=time.monotonic() - age, ids=["new"], refresh_failed=False)
            raise RuntimeError("the read failed")
    if paid:
        assert asyncio.run(main._ovt_podium_ids_for_award(Late())) == ["new"]
        return
    with pytest.raises(HTTPException) as refused:
        asyncio.run(main._ovt_podium_ids_for_award(Late()))
    assert (refused.value.status_code, refused.value.detail) == (503, "podium_unavailable")


def test_the_award_refuses_with_503_when_the_first_read_ever_fails(cold, monkeypatch):
    """Red before the change: the read's own error left the award, a 500."""
    given = []

    async def grant(ids):
        given.append(list(ids))
    monkeypatch.setattr(main, "_grant_podium_titles", grant)
    with pytest.raises(HTTPException) as refused:
        asyncio.run(main._podium_map_for_award(_Db(fail="SELECT")))
    assert (refused.value.status_code, refused.value.detail) == (503, "podium_unavailable")
    assert given == [] and main._podium_cache["ok"] is False
    # the next report's read completes, and the award has its answer
    assert asyncio.run(main._podium_map_for_award(_Db())) == {"a": 1, "b": 2, "c": 3}
    assert given == [["a", "b", "c"]]


def test_the_1v2_award_refuses_with_503_when_the_first_read_ever_fails(monkeypatch):
    """The 1v2 twin. Red before the change: the read's own error, a 500."""
    monkeypatch.setattr(main, "_ovt_podium_cache", {"at": 0.0, "ok": False, "ids": [], "refresh_failed": False})
    with pytest.raises(HTTPException) as refused:
        asyncio.run(main._ovt_podium_ids_for_award(_Db(fail="SELECT")))
    assert (refused.value.status_code, refused.value.detail) == (503, "podium_unavailable")
    assert main._ovt_podium_cache["ok"] is False
    # the next report's read completes, and the award has its answer
    assert asyncio.run(main._ovt_podium_ids_for_award(_Db())) == ["a", "b", "c"]


def test_a_failed_1v2_look_says_nothing_about_a_copy_another_look_made_meanwhile(monkeypatch):
    """Two 1v2 reports read at once: one fills the copy, the other fails after
    it. Red before the change: the fresh copy was marked as one whose refresh
    failed, and for 60 s each 1v2 award was refused."""
    monkeypatch.setattr(main, "_ovt_podium_cache",
                        {"at": time.monotonic() - 100, "ok": True, "ids": ["old"], "refresh_failed": False})

    async def body():
        begun, filled = asyncio.Event(), asyncio.Event()

        class Late(_Db):
            async def execute(self, clause, params=None):
                begun.set()
                await filled.wait()
                raise RuntimeError("the read failed")
        late = asyncio.create_task(main._ovt_podium_ids_for_award(Late()))
        await begun.wait()
        assert await main._ovt_podium_ids_for_award(_Db()) == ["a", "b", "c"]
        filled.set()
        await asyncio.wait([late])
        after = _Db()
        assert await main._ovt_podium_ids_for_award(after) == ["a", "b", "c"], "the next award"
        assert after.sent == [] and late.result() == ["a", "b", "c"]
        # control: a copy nobody replaced is still marked, and the award refuses it
        main._ovt_podium_cache["at"] = time.monotonic() - 100
        with pytest.raises(HTTPException) as refused:
            await main._ovt_podium_ids_for_award(_Db(fail="SELECT"))
        assert refused.value.status_code == 503 and main._ovt_podium_cache["refresh_failed"] is True
    asyncio.run(asyncio.wait_for(body(), 15))


def _step_over(monkeypatch, db, writes):
    @contextlib.asynccontextmanager
    async def session():
        yield db

    async def sync(sku, ids):
        writes.append((sku, list(ids)))
    monkeypatch.setattr(database, "async_session", session)
    monkeypatch.setattr(main, "_sync_podium_holders", sync)
    asyncio.run(main._podium_janitor_step())


def test_a_failed_read_of_one_board_costs_the_others_nothing(cold, monkeypatch, capsys):
    """The failed board keeps its copy and its holders, and the failure is printed."""
    kept = {"at": time.monotonic() - 45, "ok": True, "ids": ["z"], "map": {"z": 1}}
    monkeypatch.setattr(main, "_podium_2v2_cache", dict(kept))
    db, writes = _Db(fail="glicko_ratings_2v2"), []
    _step_over(monkeypatch, db, writes)
    assert writes == [(SKUS[0], ["a", "b", "c"]), (SKUS[2], ["a", "b", "c"])]
    assert main._podium_2v2_cache == kept
    assert main._podium_ffa_cache["map"] == {"a": 1, "b": 2, "c": 3}
    assert "[PODIUM] 2v2 janitor sync failed: RuntimeError" in capsys.readouterr().out
    assert db.ended == 1


def test_the_step_reads_again_whatever_the_copys_age(cold, monkeypatch):
    """A copy a read filled a moment ago is not what the holders are made from."""
    fresh = {"at": time.monotonic(), "ok": True, "ids": ["old"], "map": {"old": 1}, "refresh_failed": True}
    monkeypatch.setattr(main, "_podium_cache", fresh)
    writes = []
    _step_over(monkeypatch, _Db(), writes)
    assert writes[0] == (SKUS[0], ["a", "b", "c"])
    assert fresh["ids"] == ["a", "b", "c"] and fresh["refresh_failed"] is False


def test_the_janitor_calls_the_step_last_in_a_try_of_its_own():
    loop = ast.parse(inspect.getsource(main.queue_cleanup_loop)).body[0]
    (turn,) = [n for n in loop.body if isinstance(n, ast.While)]
    last = turn.body[-1]
    assert isinstance(last, ast.Try) and [ast.unparse(s) for s in last.body] == ["await _podium_janitor_step()"]
    assert ast.unparse(last.handlers[0].type) == "Exception" and "print(" in ast.unparse(last.handlers[0])
    callers = [n.name for n in ast.parse(open(main.__file__, encoding="utf-8").read()).body
               if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
               and any(isinstance(c, ast.Name) and c.id in ("_sync_podium_holders", "_grant_podium_titles")
                       for c in ast.walk(n))]
    assert sorted(callers) == ["_grant_podium_titles", "_podium_map_for_award", "_podium_sync_board"]


# == on a database ============================================================

class _Boards:
    """Five players with a 2v2 and an FFA rating, best first; the fourth holds
    and wears the 2v2 title."""

    @classmethod
    async def make(cls, env):
        self = cls()
        self.env = env
        self.ps = await env.players(5)
        self.item = {}
        for sku in SKUS:
            await env.conn.execute(
                "INSERT INTO shop_items (sku, kind, name, price) VALUES ($1, 'title', 'Podium', 0)"
                " ON CONFLICT (sku) DO NOTHING", sku)
            self.item[sku] = await env.conn.fetchval("SELECT id FROM shop_items WHERE sku = $1", sku)
        await env.conn.execute("UPDATE players SET last_seen = NOW() WHERE id = ANY($1::uuid[])", [p.id for p in self.ps])
        for n, p in enumerate(self.ps):
            await env.conn.execute(
                "INSERT INTO glicko_ratings_2v2 (player_id, rating, completed_series) VALUES ($1, $2, 5)",
                p.id, 1900.0 - 100 * n)
            await env.conn.execute(
                "INSERT INTO glicko_ratings_ffa (player_id, rating, games_played) VALUES ($1, $2, 5)",
                p.id, 1500.0 + 100 * n)
        two = self.item[SKUS[1]]
        await env.conn.execute(
            "INSERT INTO player_items (player_id, item_id, purchase_price) VALUES ($1, $2, 0)", self.ps[3].id, two)
        await env.conn.execute("UPDATE players SET active_title_id = $2 WHERE id = $1", self.ps[3].id, two)
        env.mp.setattr(database, "async_session", env.sm)
        return self

    async def held(self, sku):
        rows = await self.env.conn.fetch("SELECT player_id FROM player_items WHERE item_id = $1", self.item[sku])
        return sorted(str(r["player_id"]) for r in rows)

    def ids(self, *ns):
        return sorted(str(self.ps[n].id) for n in ns)


def test_one_pass_gives_each_title_to_its_three_and_takes_it_from_the_fourth(cold, monkeypatch):
    async def body(env):
        b = await _Boards.make(env)
        # 1v1: the second to the fourth stand on it, the first holds and wears its title and does not
        for n, p in enumerate(b.ps[:4]):
            await env.conn.execute(
                "INSERT INTO glicko_ratings (player_id, rating, rating_deviation, volatility, games_in_period,"
                " last_calculated, updated_at) VALUES ($1, $2, 60, 0.06, 0, NOW(), NOW())"
                " ON CONFLICT (player_id) DO UPDATE SET rating = EXCLUDED.rating", p.id, 1500.0 + 100 * n)
        for n in (0, 2):
            await env.conn.execute(
                "INSERT INTO ranked_series (id, player1_id, player2_id, status, winner_id, p1_series_wins,"
                " p2_series_wins, live_p1_points, live_p2_points, is_tournament, is_private, created_at, completed_at)"
                " VALUES (gen_random_uuid(), $1, $2, 'completed', $1, 2, 0, 0, 0, false, false, NOW(), NOW())",
                b.ps[n].id, b.ps[n + 1].id)
        await env.conn.execute(
            "INSERT INTO player_items (player_id, item_id, purchase_price) VALUES ($1, $2, 0)", b.ps[0].id, b.item[SKUS[0]])
        await env.conn.execute("UPDATE players SET active_title_id = $2 WHERE id = $1", b.ps[0].id, b.item[SKUS[0]])
        await main._podium_janitor_step()
        assert await b.held(SKUS[0]) == b.ids(1, 2, 3)
        assert await env.conn.fetchval("SELECT active_title_id FROM players WHERE id = $1", b.ps[0].id) is None
        assert await b.held(SKUS[1]) == b.ids(0, 1, 2)
        assert await b.held(SKUS[2]) == b.ids(4, 3, 2)
        assert await env.conn.fetchval("SELECT active_title_id FROM players WHERE id = $1", b.ps[3].id) is None
        # the board changes: the next pass follows it, though the copies are fresh
        await env.conn.execute("UPDATE glicko_ratings_2v2 SET rating = 2000 WHERE player_id = $1", b.ps[4].id)
        await main._podium_janitor_step()
        assert await b.held(SKUS[1]) == b.ids(4, 0, 1)
    inv_pg.case(monkeypatch, body, prefix="pod")


def test_a_second_pass_does_nothing_while_the_first_stands_at_its_boards(cold, monkeypatch, capsys):
    """The first pass is held at its first board; the second begins and ends
    meanwhile. Red without the lock: the second makes the boards of its own."""
    async def body(env):
        b = await _Boards.make(env)
        real, boards, inside, go_on = main._podium_sync_board, [], asyncio.Event(), asyncio.Event()

        async def board(db, cache, clause, sku):
            boards.append(sku)
            if len(boards) == 1:
                inside.set()
                await go_on.wait()
            await real(db, cache, clause, sku)
        env.mp.setattr(main, "_podium_sync_board", board)
        first = asyncio.create_task(main._podium_janitor_step())
        try:
            await asyncio.wait_for(inside.wait(), 15)
            await asyncio.wait_for(main._podium_janitor_step(), 15)
            assert boards == [SKUS[0]], "the second pass made boards of its own"
            assert await b.held(SKUS[1]) == b.ids(3)
        finally:
            go_on.set()
            await first
        assert boards == list(SKUS)
        assert await b.held(SKUS[1]) == b.ids(0, 1, 2)
        assert await b.held(SKUS[2]) == b.ids(4, 3, 2)
    inv_pg.case(monkeypatch, body, prefix="pod")
    assert "failed" not in capsys.readouterr().out


def test_a_process_that_does_not_get_the_lock_reads_and_writes_nothing(cold, monkeypatch):
    async def body(env):
        b = await _Boards.make(env)
        other = await env.side()
        async with other.transaction():
            assert await other.fetchval("SELECT pg_try_advisory_xact_lock(hashtext('podium_sync'))")
            await main._podium_janitor_step()
            assert await b.held(SKUS[1]) == b.ids(3)
            assert not main._podium_2v2_cache["ok"]
        await main._podium_janitor_step()          # the lock went with the transaction
        assert await b.held(SKUS[1]) == b.ids(0, 1, 2)
    inv_pg.case(monkeypatch, body, prefix="pod")


def test_the_lock_is_still_held_after_a_board_failed_in_its_savepoint(cold, monkeypatch, capsys):
    """The 2v2 read ends in an error of the database itself. While the board
    behind it is written, a second session still does not get the lock."""
    async def body(env):
        b = await _Boards.make(env)
        other = await env.side()
        real, asked = main._sync_podium_holders, []

        async def free():
            async with other.transaction():
                return await other.fetchval("SELECT pg_try_advisory_xact_lock(hashtext('podium_sync'))")

        async def sync(sku, ids):
            asked.append((sku, await free()))
            await real(sku, ids)
        env.mp.setattr(main, "_sync_podium_holders", sync)
        env.mp.setattr(main, "_PODIUM_2V2_QUERY", "SELECT 1 / (CAST(:active_days AS integer) * 0)")
        await main._podium_janitor_step()
        assert asked == [(SKUS[0], False), (SKUS[2], False)]
        assert await free() is True                # given back with the pass
        assert await b.held(SKUS[1]) == b.ids(3)
        assert await b.held(SKUS[2]) == b.ids(4, 3, 2)
    inv_pg.case(monkeypatch, body, prefix="pod")
    out = capsys.readouterr().out
    assert "[PODIUM] 2v2 janitor sync failed" in out and "division by zero" in out, out


def test_each_read_of_the_pass_runs_under_the_ten_second_limit(cold, monkeypatch):
    """The setting is read in the pass's own session before each board, also
    behind one that failed; no read is made to wait for it."""
    async def body(env):
        await _Boards.make(env)
        real, limits = main._podium_sync_board, []

        async def limit(db):
            return (await db.execute(text("SELECT current_setting('statement_timeout')"))).scalar_one()

        async def board(db, cache, clause, sku):
            limits.append(await limit(db))
            await real(db, cache, clause, sku)
        env.mp.setattr(main, "_podium_sync_board", board)
        env.mp.setattr(main, "_PODIUM_2V2_QUERY", "SELECT 1 / (CAST(:active_days AS integer) * 0)")
        await main._podium_janitor_step()
        assert limits == ["10s", "10s", "10s"]
        async with env.sm() as db:                 # control: the pass set it, for itself alone
            assert await limit(db) != "10s"
    inv_pg.case(monkeypatch, body, prefix="pod")


@pytest.mark.parametrize("board, own", [("1v1", "0"), ("1v1", "20s"), ("1v2", "20s"), ("2v2", "20s")])
def test_a_podium_read_that_waits_ends_after_its_five_seconds_and_binds_nothing_behind_it(cold, monkeypatch, board, own):
    """A side session holds the board's table, as a migration does. The look of a report (1v1, 1v2) answers
    503, the look of a page (2v2, as FFA) the copy it has. Behind it, and behind a look that completes, the
    transaction has the limit it had before: none, or 20 s of its own. Red before the change: the look waits
    as long as the lock is held."""
    monkeypatch.setattr(main, "_ovt_podium_cache", {"at": 0.0, "ok": False, "ids": [], "refresh_failed": False})
    table, look, cache = {
        "1v1": ("glicko_ratings", main._podium_map_for_award, main._podium_cache),
        "1v2": ("ovt_matches", main._ovt_podium_ids_for_award, main._ovt_podium_cache),
        "2v2": ("glicko_ratings_2v2", main._podium_map_2v2, main._podium_2v2_cache)}[board]

    async def body(env):
        b = await _Boards.make(env)
        other = await env.side()

        async def limit(db):
            return (await db.execute(text("SELECT current_setting('statement_timeout')"))).scalar_one()
        async with env.sm() as db:
            await db.execute(text("SELECT set_config('statement_timeout', CAST(:own AS text), true)"), {"own": own})
            async with other.transaction():
                await other.execute(f"LOCK TABLE {table} IN ACCESS EXCLUSIVE MODE")
                began = time.monotonic()
                if board == "2v2":
                    assert await asyncio.wait_for(look(db), 15) == {}
                else:
                    with pytest.raises(HTTPException) as refused:
                        await asyncio.wait_for(look(db), 15)
                    assert (refused.value.status_code, refused.value.detail) == (503, "podium_unavailable")
                assert 4 < time.monotonic() - began < 12 and cache["ok"] is False
                assert await limit(db) == own, "behind the look that failed"
            # nobody has a ranked or a 1v2 game here
            want = {str(p.id): n + 1 for n, p in enumerate(b.ps[:3])} if board == "2v2" else {} if board == "1v1" else []
            assert await look(db) == want
            assert cache["ok"] is True and await limit(db) == own, "behind the look that completed"
    inv_pg.case(monkeypatch, body, prefix="pod")


def test_a_held_row_ends_the_board_that_waits_for_it_and_no_other(cold, monkeypatch, capsys):
    """Another transaction holds the fourth player's title row: the 2v2 board
    gives up after its 2 s, the FFA board is made, the next pass finishes."""
    async def body(env):
        b = await _Boards.make(env)
        other = await env.side()
        async with other.transaction():
            await other.execute("SELECT 1 FROM player_items WHERE item_id = $1 FOR UPDATE", b.item[SKUS[1]])
            await asyncio.wait_for(main._podium_janitor_step(), 15)
            assert await b.held(SKUS[1]) == b.ids(3)
            assert await b.held(SKUS[2]) == b.ids(4, 3, 2)
        await main._podium_janitor_step()
        assert await b.held(SKUS[1]) == b.ids(0, 1, 2)
    inv_pg.case(monkeypatch, body, prefix="pod")
    assert f"[PODIUM] {SKUS[1]} holder sync failed" in capsys.readouterr().out


def test_of_players_equal_at_the_third_place_the_one_the_board_shows_third_holds_the_title(cold, monkeypatch):
    """Twelve players of one rating stand behind the first two. The 1v1 board
    orders them by their id, and the title goes to the one it shows third."""
    async def body(env):
        b = await _Boards.make(env)
        first, second, *equal = b.ps + await env.players(9)
        await env.conn.execute("UPDATE players SET last_seen = NOW() WHERE id = ANY($1::uuid[])", [p.id for p in equal])
        for p, rating in ((first, 2000.0), (second, 1900.0), *((p, 1800.0) for p in equal)):
            await env.conn.execute(
                "INSERT INTO glicko_ratings (player_id, rating, rating_deviation, volatility, games_in_period,"
                " last_calculated, updated_at) VALUES ($1, $2, 60, 0.06, 0, NOW(), NOW())"
                " ON CONFLICT (player_id) DO UPDATE SET rating = EXCLUDED.rating", p.id, rating)
        for p in (second, *equal):
            await env.conn.execute(
                "INSERT INTO ranked_series (id, player1_id, player2_id, status, winner_id, p1_series_wins,"
                " p2_series_wins, live_p1_points, live_p2_points, is_tournament, is_private, created_at, completed_at)"
                " VALUES (gen_random_uuid(), $1, $2, 'completed', $1, 2, 0, 0, 0, false, false, NOW(), NOW())",
                first.id, p.id)
        third = min(equal, key=lambda p: p.id)
        async with env.sm() as db:
            shown = await main.get_leaderboard(limit=3, offset=0, min_matches=1, include_inactive=False, db=db)
        assert [e.steam_id for e in shown.entries] == [first.sid, second.sid, third.sid]
        await main._podium_janitor_step()
        assert main._podium_cache["ids"] == [str(p.id) for p in (first, second, third)]
        assert await b.held(SKUS[0]) == sorted(str(p.id) for p in (first, second, third))
    inv_pg.case(monkeypatch, body, prefix="pod")


@pytest.mark.parametrize("mode, table, count", [(1, "glicko_ratings_2v2", "completed_series"), (2, "glicko_ratings_ffa", "games_played")], ids=["2v2", "ffa"])
def test_a_tie_at_the_third_place_of_a_ladder_board_goes_by_the_id_on_the_board_and_for_its_title(cold, monkeypatch, mode, table, count):
    """Two who only ever play as a pair have the same 2v2 rating. Twelve of one
    rating stand behind the first two: board and title name the same third."""
    async def body(env):
        b = await _Boards.make(env)
        first, second, *equal = b.ps + await env.players(9)
        await env.conn.execute("UPDATE players SET last_seen = NOW() WHERE id = ANY($1::uuid[])", [p.id for p in equal])
        for p, rating in ((first, 2900.0), (second, 2800.0), *((p, 2700.0) for p in equal)):
            await env.conn.execute(
                f"INSERT INTO {table} (player_id, rating, {count}) VALUES ($1, $2, 5)"
                " ON CONFLICT (player_id) DO UPDATE SET rating = EXCLUDED.rating", p.id, rating)
        order = [first, second, *sorted(equal, key=lambda p: p.id)]
        async with env.sm() as db:
            if mode == 1:
                shown = await main.team_leaderboard(limit=200, min_series=1, sort_by="rating", include_inactive=False, db=db)
            else:
                shown = await main.ffa_leaderboard(limit=200, min_games=1, sort_by="rating", include_inactive=False, db=db)
        assert [e.steam_id for e in shown.entries] == [p.sid for p in order]
        await main._podium_janitor_step()
        assert await b.held(SKUS[mode]) == sorted(str(p.id) for p in order[:3])
    inv_pg.case(monkeypatch, body, prefix="pod")


@pytest.mark.parametrize("board", [
    lambda db: main.team_leaderboard(limit=200, min_series=1, sort_by="rating", include_inactive=False, db=db),
    lambda db: main.ffa_leaderboard(limit=200, min_games=1, sort_by="rating", include_inactive=False, db=db),
], ids=["2v2", "ffa"])
def test_a_board_answers_in_a_transaction_that_may_not_write(cold, monkeypatch, board):
    """Red before the change: the board wrote the title in a second session,
    which its own transaction's READ ONLY does not reach."""
    async def body(env):
        b = await _Boards.make(env)
        opened = []

        def session():
            opened.append(1)
            return env.sm()
        env.mp.setattr(database, "async_session", session)
        async with env.sm() as db:
            await db.execute(text("SET TRANSACTION READ ONLY"))
            out = await board(db)
            await db.rollback()
        assert out is not None and main._podium_2v2_cache["ok"] and main._podium_ffa_cache["ok"]
        assert opened == []
        assert await b.held(SKUS[1]) == b.ids(3) and await b.held(SKUS[2]) == []
    inv_pg.case(monkeypatch, body, prefix="pod")
