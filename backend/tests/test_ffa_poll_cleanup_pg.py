"""The FFA poll and the janitor's closers, against PostgreSQL.

Four rules, each driven through the real poll route or one real pass of the
janitor loop, on a case schema of its own (cf_pg):

  1. a poll never deletes the queue rows of somebody else's running sitting,
     however long ago that lobby was locked;
  2. the janitor closes one lobby (or series) at a time: a refusal, an error
     or a stop costs that one and no other, and a stake is returned once;
  3. a poll sends the statements counted here and sweeps nobody else's row;
  4. a locked row whose lobby (1v2: series) has no row is swept once it is old.

A mutant is the product's own function with one text changed, compiled in a
copy of main's namespace (test_qclose1_pg.mutant); its test shows the case's
own check failing on it. Needs CF_TEST_PG_DSN, as test_qclose1_pg does. All
ids are invented.
"""

import inspect
import os
import sys

import pytest
from fastapi import HTTPException
from sqlalchemy import event

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))

import cf_asm  # noqa: E402
import main  # noqa: E402
import test_qclose1_pg as q  # noqa: E402

HOUR = 3600.0


class Raw:
    """The statements the application's engine sends, in order, whitespace
    folded, with "COMMIT" between transactions. The harness's own lock probe
    is left out."""

    def __init__(self, env):
        self.engine = env.engine.sync_engine
        self.out = []

    def _stmt(self, conn, cursor, statement, parameters, context, executemany):
        if not conn.info.get(cf_asm._PROBE_MARK):
            self.out.append(" ".join(statement.split()))

    def _commit(self, conn):
        self.out.append("COMMIT")

    def __enter__(self):
        event.listen(self.engine, "before_cursor_execute", self._stmt)
        event.listen(self.engine, "commit", self._commit)
        return self

    def __exit__(self, *exc):
        event.remove(self.engine, "before_cursor_execute", self._stmt)
        event.remove(self.engine, "commit", self._commit)

    @property
    def statements(self):
        return [s for s in self.out if s != "COMMIT"]

    @property
    def transactions(self):
        out = [[]]
        for s in self.out:
            if s == "COMMIT":
                out.append([])
            else:
                out[-1].append(s)
        return out


async def searcher(env, *, polled_s=1.0):
    """A player in the FFA search whose client last polled `polled_s` ago."""
    ((pid, sid),) = await q.people(env, 1, "search")
    await env.conn.execute(
        "INSERT INTO ffa_queue (player_id, steam_id, display_name, status, joined_at,"
        "  last_polled, mod_version)"
        " VALUES ($1, $2, 'search', 'searching', clock_timestamp() - make_interval(secs => 100),"
        "         clock_timestamp() - make_interval(secs => $3), '1.41.0')",
        pid, sid, float(polled_s))
    return pid, sid


async def poll_as(env, sid):
    a = await env.poll(None, 0, steam_id=sid)
    assert a.status == 200, a
    return a


async def seat_rows(env, lob):
    return await env.conn.fetchval(
        "SELECT count(*) FROM ffa_queue WHERE series_id = $1 AND player_id = ANY($2::uuid[])",
        lob.lid, lob.pids)


async def recorded_game(env, lob, key, ended_s):
    await env.conn.execute(
        "INSERT INTO ffa_matches (id, lobby_id, photon_room_id, player_count, ended_at)"
        " VALUES ($1, $2, $3, $4, clock_timestamp() - make_interval(secs => $5))",
        cf_asm.fixture_uuid("fpc-match", key), lob.lid, "ffa_fpc_%s_r1" % key, len(lob.pids),
        float(ended_s))


async def long_sitting(env, key, ended_s):
    """Three seats locked 3 h 10 min ago, silent on the queue since (a client
    in a game does not poll it), the last game recorded `ended_s` ago."""
    lob = await env.lobby(3, t=3 * HOUR + 600, gated=False, games_played=1)
    await q.age_queue(env, lob, matched_s=3 * HOUR + 600, polled_s=600)
    await recorded_game(env, lob, key, ended_s)
    return lob


# -- 1: a sitting of more than three hours keeps its rows ---------------------

def test_somebody_elses_poll_keeps_the_seats_of_a_long_sitting(monkeypatch):
    async def body(env):
        lob = await long_sitting(env, "keeps", 60)
        _pid, sid = await searcher(env)
        assert await seat_rows(env, lob) == 3
        a = await poll_as(env, sid)
        assert a["status"] == "searching", a
        assert await seat_rows(env, lob) == 3, "a poll deleted the seats of a running sitting"
    q.run(monkeypatch, body)


def test_the_janitor_keeps_a_running_long_sitting_and_frees_a_finished_one(monkeypatch):
    """What removes the rows instead. A sitting whose last game is a minute
    old keeps its seats through a pass; one whose last game is two hours old
    is closed by the pass, and its rows go with it; rows left under a lobby
    that somebody else already closed go in the next pass."""
    async def body(env):
        running = await long_sitting(env, "running", 60)
        finished = await long_sitting(env, "finished", 2 * HOUR)
        closed = await long_sitting(env, "closed", 2 * HOUR)
        await env.set_lobby(closed, status="completed")
        _pid, sid = await searcher(env)
        await poll_as(env, sid)
        await q.tick(env, main.queue_cleanup_loop)
        assert (await env.lobby_row(running))["status"] == "active"
        assert await seat_rows(env, running) == 3
        assert (await env.lobby_row(finished))["status"] == "completed"
        assert await seat_rows(env, finished) == 0
        assert await seat_rows(env, closed) == 0
    q.run(monkeypatch, body)


# -- 2: one lobby, one savepoint, one commit ----------------------------------

QUIET_DONE = "Abandoned lobby closed (nobody online)"


async def three_lobbies(env, kind):
    """Three lobbies that one closer of the pass takes, a 100-gold wager on
    each, as (lobby, bettor id)."""
    age = {"dead": 1900.0, "dispersed": 3700.0, "quiet": 600.0}[kind]
    out = []
    for _ in range(3):
        lob = await env.lobby(4, t=age, gated=False)
        if kind == "dead":
            await q.age_queue(env, lob, polled_s=1200)
        bettor, _sid = await env.bettor()
        await env.wager(lob, bettor, lob.pids[0])
        out.append((lob, bettor))
    return out


async def money(env, lob, bettor):
    """(is the wager settled, refunds in the ledger, the stake still taken)"""
    (bet,) = await env.bets(lob)
    spent = await env.conn.fetchval("SELECT gold_spent FROM players WHERE id = $1", bettor)
    return bet["settled_at"] is not None, await env.refunds(lob), spent


STAKE_TAKEN = (False, 0, 100)
STAKE_BACK = (True, 1, 0)


def refuse_the_first(env, groups):
    """The service check refuses whichever of `groups` ({id: its player ids})
    the pass asks about first, and that one again each time after. So the
    refused one is never the last, whatever order the reads return."""
    real = main._assert_no_service_subject
    seen = {}

    async def check(db, affected_player_ids=(), affected_steam_ids=()):
        ids = {str(p) for p in affected_player_ids or ()}
        for gid, pids in groups.items():
            if ids & {str(p) for p in pids}:
                if seen.setdefault("gid", gid) == gid:
                    raise HTTPException(status_code=403, detail="service_account_forbidden")
        return await real(db, affected_player_ids=affected_player_ids,
                          affected_steam_ids=affected_steam_ids)
    env.mp.setattr(main, "_assert_no_service_subject", check)
    return seen


@pytest.mark.parametrize("kind, closed_as", [
    ("dead", ("canceled", "janitor_dead_lock")),
    ("dispersed", ("completed", "dispersed_close")),
    ("quiet", ("completed", "quiet_close"))])
def test_one_refused_lobby_does_not_stop_the_others(monkeypatch, kind, closed_as):
    """The gated=False lobbies still carry seat rows, so the close record
    names the closer that took each."""
    async def body(env):
        three = await three_lobbies(env, kind)
        seen = refuse_the_first(env, {lob.lid: lob.pids for lob, _b in three})
        await q.tick(env, main.queue_cleanup_loop)
        assert "gid" in seen, "no closer looked at the lobbies"
        for lob, bettor in three:
            r = await env.lobby_row(lob)
            if lob.lid == seen["gid"]:
                assert r["status"] == "active", r["status"]
                assert await seat_rows(env, lob) == 4
                assert await money(env, lob, bettor) == STAKE_TAKEN
            else:
                assert (r["status"], r["dissolve_path"]) == closed_as
                assert await seat_rows(env, lob) == 0
                assert await money(env, lob, bettor) == STAKE_BACK
        said = [ln for ln in env.lines
                if "%s lobby left for the next pass: %s" % (kind, seen["gid"]) in ln]
        assert len(said) == 1 and "service_account_forbidden" in said[0], said
    q.run(monkeypatch, body)


async def stopped_in_the_second(env, fn):
    """One pass that is stopped (the task ends, as on a restart) in the second
    of three quiet lobbies, after that lobby's stake was already moved and
    before its commit. Returns (the three, the closed ones)."""
    three = await three_lobbies(env, "quiet")
    ids = {lob.lid for lob, _b in three}
    real = main._reconcile_ffa_lobby_bets
    calls = []

    async def reconcile(db, lobby_id, reason, *a, **k):
        await real(db, lobby_id, reason, *a, **k)
        if lobby_id in ids:
            calls.append(lobby_id)
            if len(calls) == 2:
                raise q._StopTick()
    env.mp.setattr(main, "_reconcile_ffa_lobby_bets", reconcile)
    try:
        await q.tick(env, fn())
    finally:
        env.mp.setattr(main, "_reconcile_ffa_lobby_bets", real)
    assert len(calls) == 2, calls
    done = [(lob, b) for lob, b in three if (await env.lobby_row(lob))["status"] != "active"]
    return three, done


def test_a_pass_stopped_in_the_second_of_three_pays_every_stake_once(monkeypatch):
    async def body(env):
        three, done = await stopped_in_the_second(env, lambda: main.queue_cleanup_loop)
        # The first is finished, the second and the third are as they were.
        assert len(done) == 1, len(done)
        for lob, bettor in three:
            want = STAKE_BACK if (lob, bettor) in done else STAKE_TAKEN
            assert await money(env, lob, bettor) == want
        # No member of the closed one meets it with his seat row standing.
        lob, _b = done[0]
        assert await seat_rows(env, lob) == 0
        a = await poll_as(env, lob.sids[0])
        assert a["status"] == "not_in_queue", a
        # The next pass finishes the rest; the first one's stake stays paid once.
        await q.tick(env, main.queue_cleanup_loop)
        for lob, bettor in three:
            assert (await env.lobby_row(lob))["status"] == "completed"
            assert await money(env, lob, bettor) == STAKE_BACK
    q.run(monkeypatch, body)


def test_no_two_lobbies_are_closed_in_one_transaction(monkeypatch):
    async def body(env):
        await three_lobbies(env, "quiet")
        with Raw(env) as raw:
            await q.tick(env, main.queue_cleanup_loop)
        closes = [sum(s.startswith("UPDATE ffa_lobbies SET status='completed'") for s in txn)
                  for txn in raw.transactions]
        assert sum(closes) == 3 and max(closes) == 1, [n for n in closes if n]
    q.run(monkeypatch, body)


async def refused_commit(env, fn):
    """The commit of the first quiet lobby fails. Returns (the three, its id)."""
    three = await three_lobbies(env, "quiet")
    ids = {lob.lid for lob, _b in three}
    real, real_commit = main._reconcile_ffa_lobby_bets, cf_asm.RecSession.commit
    state = {"gid": None, "armed": False}

    async def reconcile(db, lobby_id, reason, *a, **k):
        await real(db, lobby_id, reason, *a, **k)
        if lobby_id in ids and state["gid"] is None:
            state.update(gid=lobby_id, armed=True)

    async def commit(self):
        if state["armed"]:
            state["armed"] = False
            raise RuntimeError("the commit failed")
        await real_commit(self)
    env.mp.setattr(main, "_reconcile_ffa_lobby_bets", reconcile)
    env.mp.setattr(cf_asm.RecSession, "commit", commit)
    await q.tick(env, fn())
    assert state["gid"] is not None and not state["armed"], state
    return three, state["gid"]


def said_closed(env, lid):
    return sum(QUIET_DONE in ln and str(lid) in ln for ln in env.lines)


def test_closed_is_said_only_after_the_commit(monkeypatch):
    async def body(env):
        three, gid = await refused_commit(env, lambda: main.queue_cleanup_loop)
        for lob, bettor in three:
            closed = lob.lid != gid
            assert ((await env.lobby_row(lob))["status"] == "completed") is closed
            assert await money(env, lob, bettor) == (STAKE_BACK if closed else STAKE_TAKEN)
            assert said_closed(env, lob.lid) == (1 if closed else 0)
    q.run(monkeypatch, body)


# The quiet close's own lines, for the mutants (each stands once in the loop).
_FAILED = 'print(f"[FFA-CLEANUP] quiet lobby left for the next pass: '
_COMMIT = (" " * 24 + "await db.commit()\n" + " " * 20 + "except Exception as ex:\n"
           + " " * 24 + "await db.rollback()\n" + " " * 24 + _FAILED)
_PAID = 'await _reconcile_ffa_lobby_bets(db, qrow["id"], "nobody online close")\n'
_ROWS = (_PAID + " " * 28 + "await db.execute(\n"
         + " " * 32 + 'text("""DELETE FROM ffa_queue\n'
         + " " * 36 + "WHERE player_id IN (\n"
         + " " * 40 + "SELECT player_id FROM ffa_queue\n"
         + " " * 40 + "WHERE series_id = :lid\n")


def loop_mutant(old, new):
    return lambda: q.mutant(main.queue_cleanup_loop, old, new)


def test_mutant_a_refusal_that_ends_the_pass_is_red(monkeypatch):
    async def body(env):
        three = await three_lobbies(env, "quiet")
        refuse_the_first(env, {lob.lid: lob.pids for lob, _b in three})
        await q.tick(env, loop_mutant(_FAILED, "raise; " + _FAILED)())
        got = [(await env.lobby_row(lob))["status"] for lob, _b in three]
        print("RED refusal-ends-the-pass", got)
        assert got == ["active"] * 3, got
    q.run(monkeypatch, body)


def test_mutant_no_commit_for_each_lobby_is_red(monkeypatch):
    async def body(env):
        _three, done = await stopped_in_the_second(
            env, loop_mutant(_COMMIT, _COMMIT.replace("await db.commit()", "pass", 1)))
        print("RED no-commit-per-lobby", len(done))
        assert done == []
    q.run(monkeypatch, body)


def test_mutant_the_queue_rows_left_behind_is_red(monkeypatch):
    async def body(env):
        _three, done = await stopped_in_the_second(
            env, loop_mutant(_ROWS, _ROWS[:-1] + " AND FALSE\n"))
        (lob, _b), = done
        a = await poll_as(env, lob.sids[0])
        print("RED rows-left-behind", await seat_rows(env, lob), a["status"])
        assert a["status"] == "searching", a
    q.run(monkeypatch, body)


def test_mutant_closed_said_before_the_commit_is_red(monkeypatch):
    async def body(env):
        early = 'print(f"[FFA-CLEANUP] %s: {qrow[\'id\']}")\n' % QUIET_DONE
        _three, gid = await refused_commit(
            env, loop_mutant(_PAID, _PAID + " " * 28 + early))
        print("RED said-before-the-commit", said_closed(env, gid))
        assert said_closed(env, gid) == 1
    q.run(monkeypatch, body)


async def team_wager(env, gid):
    bettor, _sid = await env.bettor()
    await env.conn.execute("UPDATE players SET gold_spent = 100 WHERE id = $1", bettor)
    await env.conn.execute(
        "INSERT INTO gold_transactions (player_id, amount, reason, reference_id, created_at)"
        " VALUES ($1, -100, 'team_bet_stake', $2, now())", bettor, str(gid))
    await env.conn.execute(
        "INSERT INTO team_bets (player_id, team_series_id, bet_on_team, amount, odds_multiplier)"
        " VALUES ($1, $2, 1, 100, 2.0)", bettor, gid)
    return bettor


@pytest.mark.parametrize("made, reason, called", [
    ({"age_s": 600, "room_s": 500, "polled_s": 120}, "stale_queue_rows", "stale series"),
    ({"age_s": 7200, "room_s": 7200}, "rowless_husk", "rowless husk")])
def test_one_refused_2v2_series_does_not_stop_the_others(monkeypatch, made, reason, called):
    async def body(env):
        groups, bettors = {}, {}
        for _ in range(3):
            gid, ps = await q.team_group(env, **made)
            groups[gid] = [pid for pid, _sid in ps]
            bettors[gid] = await team_wager(env, gid)
        seen = refuse_the_first(env, groups)
        await q.tick(env, main.team_queue_cleanup_loop)
        for gid in groups:
            kept = gid == seen["gid"]
            assert await q.row(env, "team", gid) == (
                ("active", None) if kept else ("cancelled", reason))
            settled = await env.conn.fetchval(
                "SELECT settled_at IS NOT NULL FROM team_bets WHERE team_series_id = $1", gid)
            spent = await env.conn.fetchval(
                "SELECT gold_spent FROM players WHERE id = $1", bettors[gid])
            assert (settled, spent) == ((False, 100) if kept else (True, 0))
        assert sum("%s left for the next pass: %s" % (called, seen["gid"]) in ln
                   for ln in env.lines) == 1
    q.run(monkeypatch, body)


def test_one_refused_1v2_series_does_not_stop_the_others(monkeypatch):
    async def body(env):
        groups = {}
        for _ in range(3):
            gid, ps = await q.ovt_group(env, age_s=2400, polled_s=1200)
            groups[gid] = [pid for pid, _sid in ps]
        seen = refuse_the_first(env, groups)
        await q.tick(env, main.queue_cleanup_loop)
        for gid in groups:
            kept = gid == seen["gid"]
            assert await q.row(env, "ovt", gid) == (
                ("active", None) if kept else ("canceled", "janitor_dead_lock"))
            left = await env.conn.fetchval(
                "SELECT count(*) FROM ovt_queue WHERE series_id = $1", gid)
            assert left == (3 if kept else 0)
    q.run(monkeypatch, body)


# -- 3: fewer statements in the poll ------------------------------------------

async def open_lobby(env):
    lob = await env.lobby(3, t=5.0, gated=False)
    await env.conn.execute("DELETE FROM ffa_assembly_seats WHERE lobby_id = $1", lob.lid)
    await env.set_lobby(lob, status="open")
    await env.conn.execute(
        "UPDATE ffa_queue SET status = 'lobby', slot = NULL, matched_at = NULL,"
        "  room_name = NULL, room_region = NULL WHERE series_id = $1", lob.lid)
    return lob.sids[0]


async def locked_lobby(env):
    lob = await env.lobby(3, t=5.0, gated=False)
    await env.conn.execute("DELETE FROM ffa_assembly_seats WHERE lobby_id = $1", lob.lid)
    return lob.sids[0]


async def one_search(env):
    return (await searcher(env))[1]


def lock_order(statements):
    """Whether one poll took its locks in A1's order: every identity, then the
    lobby (if there is one), then every queue row."""
    ids = [i for i, s in enumerate(statements) if "pg_advisory_xact_lock" in s]
    lobby, rows = ([i for i, s in enumerate(statements)
                    if s.startswith("SELECT 1 FROM " + t) and s.endswith("FOR UPDATE")]
                   for t in ("ffa_lobbies", "ffa_queue"))
    return max(ids) < min(lobby + rows) and max(lobby, default=-1) < min(rows)


# What one poll sends, without the session check (three more in production)
# and with the service account's id cached. Before this change: 15, 26, 29.
@pytest.mark.parametrize("shape, status, sent", [
    (one_search, "searching", 10),
    (open_lobby, "lobby", 22),
    (locked_lobby, "ready_join", 25)])
def test_the_statements_of_one_poll(monkeypatch, shape, status, sent):
    async def body(env):
        sid = await shape(env)
        await poll_as(env, sid)                       # fills the service id cache
        with Raw(env) as raw:
            a = await poll_as(env, sid)
        assert a["status"] == status, a
        print("POLL", status, len(raw.statements))
        for s in raw.statements:
            print("   ", s[:110])
        assert not [s for s in raw.statements if s.startswith("DELETE FROM ffa_queue")]
        assert len(raw.statements) == sent, len(raw.statements)
        # The locks stay: the caller's identity, his row, and the lobby's.
        assert sum("pg_advisory_xact_lock" in s for s in raw.statements) == \
            (1 if status == "searching" else 3)
        assert sum(s.startswith("SELECT 1 FROM ffa_queue") and s.endswith("FOR UPDATE")
                   for s in raw.statements) == (1 if status == "searching" else 3)
        assert sum(s.startswith("SELECT 1 FROM ffa_lobbies") and s.endswith("FOR UPDATE")
                   for s in raw.statements) == (0 if status == "searching" else 1)
        assert lock_order(raw.statements), "the locks are taken in another order"
    q.run(monkeypatch, body)


@pytest.mark.parametrize("shape, status", [(open_lobby, "lobby"), (locked_lobby, "ready_join")])
def test_mutant_the_queue_rows_locked_before_the_lobby_is_red(monkeypatch, shape, status):
    """The same statements, as many of each, and only their order moved: the
    counts above do not see it, lock_order does."""
    async def body(env):
        sid = await shape(env)
        await poll_as(env, sid)
        with Raw(env) as raw:
            await poll_as(env, sid)
        src = inspect.getsource(main._lock_snapshot_rows)
        rows = "    await _lock_queue_rows_ordered(db, table, list(player_ids or ()))\n"
        head = "    for ptable, pid in sorted(\n"
        assert src.count(rows) == 1 and src.count(head) == 1
        ns = dict(vars(main))
        exec(compile(src.replace(rows, "").replace(head, rows + head), "<lock-order-mutant>", "exec"), ns)
        env.mp.setattr(main, "_lock_snapshot_rows", ns["_lock_snapshot_rows"])
        with Raw(env) as moved:
            a = await poll_as(env, sid)
        assert a["status"] == status, a
        print("RED lock-order", status, lock_order(moved.statements))
        assert sorted(moved.statements) == sorted(raw.statements)
        assert lock_order(raw.statements) and not lock_order(moved.statements)
    q.run(monkeypatch, body)


async def filled(env):
    """The caller, two others polled 30 and 60 s ago, one silent for 90 s and
    a service account polled just now. Returns the caller's steam id."""
    _p, caller = await searcher(env)
    for ago in (30, 60, 90):
        await searcher(env, polled_s=ago)
    _p, service = await searcher(env)
    env.mp.setattr(main, "SPECTATE_BROADCAST_STEAM_IDS", {service})
    return caller


def test_the_answer_of_a_search_is_as_before(monkeypatch):
    """Control, green before and after: the whole answer on one filled queue,
    written out. The silent one and the service account are not counted."""
    async def body(env):
        a = await poll_as(env, await filled(env))
        assert a.body == {"status": "searching", "queue_count": 3, "players_needed": 3,
                          "gather_seconds_left": -1}, a
    q.run(monkeypatch, body)


async def gather_after(env, fn=None):
    """The gather window's start after a poll of `filled`, from a window that
    stood open: only the caller was heard within 10 s, so it closes."""
    sid = await filled(env)
    if fn is not None:
        env.mp.setattr(main, "_ffa_queue_poll_inner", fn)
        fn.__globals__["_ffa_gather_started_mono"] = env.mono - 5
    env.mp.setattr(main, "_ffa_gather_started_mono", env.mono - 5)
    await poll_as(env, sid)
    return (fn.__globals__ if fn is not None else vars(main))["_ffa_gather_started_mono"]


def test_the_gather_window_reads_the_ten_second_pool(monkeypatch):
    async def body(env):
        assert await gather_after(env) is None
    q.run(monkeypatch, body)


def test_mutant_the_pool_counted_at_75_seconds_is_red(monkeypatch):
    async def body(env):
        fn = q.mutant(main._ffa_queue_poll_inner, "INTERVAL '10 seconds') AS pool",
                      "INTERVAL '75 seconds') AS pool")
        got = await gather_after(env, fn)
        print("RED pool-at-75", got)
        assert got is not None
    q.run(monkeypatch, body)


def test_a_silent_search_waits_for_the_janitor(monkeypatch):
    """A poll leaves the silent row alone and does not count it; the next
    pass takes it, and leaves the one that still polls."""
    async def body(env):
        silent, _sid = await searcher(env, polled_s=90)
        caller, sid = await searcher(env)
        a = await poll_as(env, sid)
        assert a["queue_count"] == 1, a

        async def standing():
            return {r[0] for r in await env.conn.fetch(
                "SELECT player_id FROM ffa_queue WHERE player_id = ANY($1::uuid[])",
                [silent, caller])}
        assert await standing() == {silent, caller}
        await q.tick(env, main.queue_cleanup_loop)
        assert await standing() == {caller}
    q.run(monkeypatch, body)


def test_the_heartbeat_is_written_and_a_service_account_writes_none(monkeypatch):
    """Control, green before and after: the poll moves the caller's
    last_polled; the service account's is refused before the write."""
    async def body(env):
        pid, sid = await searcher(env, polled_s=8)

        async def age():
            return await env.conn.fetchval(
                "SELECT EXTRACT(EPOCH FROM clock_timestamp() - last_polled)::float8"
                " FROM ffa_queue WHERE player_id = $1", pid)
        assert await age() >= 8
        await poll_as(env, sid)
        assert await age() < 8
        await env.conn.execute(
            "UPDATE ffa_queue SET last_polled = clock_timestamp() - interval '8 seconds'"
            " WHERE player_id = $1", pid)
        env.mp.setattr(main, "SPECTATE_BROADCAST_STEAM_IDS", {sid})
        a = await env.poll(None, 0, steam_id=sid)
        assert (a.status, a.body) == (403, "service_account_forbidden"), a
        assert await age() >= 8
    q.run(monkeypatch, body)


# -- 4: a locked row whose lobby or series has no row -------------------------

async def orphan(env, table, polled_s):
    """A locked row that names a lobby (1v2: a series) that does not exist."""
    ((pid, sid),) = await q.people(env, 1, "orphan")
    await env.conn.execute(
        "INSERT INTO %s (player_id, steam_id, display_name, status, series_id,"
        "  matched_at, last_polled)"
        " VALUES ($1, $2, 'orphan', 'ready_join', $3,"
        "         clock_timestamp() - make_interval(secs => $4),"
        "         clock_timestamp() - make_interval(secs => $4))" % table,
        pid, sid, cf_asm.fixture_uuid("fpc-nowhere", sid), float(polled_s))
    return pid


async def live_seats(env, table):
    """The seats of a running game that have not polled for two hours."""
    if table == "ffa_queue":
        lob = await long_sitting(env, "seats", 60)
        await q.age_queue(env, lob, polled_s=2 * HOUR)
        return set(lob.pids)
    gid, ps = await q.ovt_group(env, age_s=2 * HOUR, polled_s=2 * HOUR)
    await q.stamp(env, "ovt", gid, 300)
    return {pid for pid, _sid in ps}


async def swept(env, table, loop_fn):
    """One pass over an old orphan, a young one and a running game's seats.
    Returns (does the old one stand, do all the others)."""
    old = await orphan(env, table, 2 * HOUR)
    others = await live_seats(env, table) | {await orphan(env, table, 600)}
    await q.tick(env, loop_fn)
    left = {r[0] for r in await env.conn.fetch(
        "SELECT player_id FROM %s WHERE player_id = ANY($1::uuid[])" % table, [old, *others])}
    return old in left, others <= left


@pytest.mark.parametrize("table", ["ffa_queue", "ovt_queue"])
def test_a_locked_row_without_a_lobby_is_swept_and_a_live_seat_is_not(monkeypatch, table):
    async def body(env):
        assert await swept(env, table, main.queue_cleanup_loop) == (False, True)
    q.run(monkeypatch, body)


@pytest.mark.parametrize("table, alias", [("ffa_queue", "l"), ("ovt_queue", "s")])
def test_mutant_the_plain_comparison_is_red(monkeypatch, table, alias):
    async def body(env):
        fn = q.mutant(main.queue_cleanup_loop, alias + ".status IS NOT DISTINCT FROM 'active')",
                      alias + ".status = 'active')")
        got = await swept(env, table, fn)
        print("RED plain-comparison", table, got)
        assert got == (True, True), got
    q.run(monkeypatch, body)
