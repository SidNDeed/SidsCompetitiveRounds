"""TOUR-ACTIVATE-RECHECK: the tournament activation pass
(tournaments._activate_ready_matches, with the scheduled flip and the legacy
bye repair it runs) against concurrent writers of the same rows, on
PostgreSQL (inv_pg's case harness, CF_TEST_PG_DSN; the data invented).

Most cases force one interleaving with two sessions. The pass under test (P)
runs in a session wrapper that can stop once, after a named statement of the
pass has returned; the other transaction (A, or an operator's statement) then
runs and commits, or stays open; then P goes on and commits. A case that
holds a row in another transaction observes whether P returned or waited:
P's return, or P's backend listed as waiting on the holder's locks
(pg_blocking_pids), whichever is seen first; never a measure of elapsed time.
Every case releases its holders and then lets go of, or cancels, and awaits
its workers in a `finally`.

  1   P = a pass (the tick's call), stopped after its read of the pending
      matches. A = the report hook's advance of the last undecided feeder: it
      decides the feeder, activates the next match and commits. Required: the
      next match keeps A's series, the pair has one tournament series, and no
      tournament series is left without a bracket row.
  1M  The mirror order. P = the report hook's advance of an unrelated match of
      the same tournament, stopped at the same read inside its own pass. A = a
      pass (the tick's call) that activates the next match, both feeders
      decided earlier, and commits. Required: as in 1.
  2   In flight. Both feeders decided, the next match pending. A = a pass that
      has written the next match and flushed, and is not committed. P = a
      pass. Required: P returns while A is still open (not seen waiting on
      A), P ran its lock statement on the match and got no row, P printed
      exactly one line that names the match and says it is held, and P has
      written nothing for that match; after A commits, the match carries A's
      series and the pair has one.
  3   A feeder changes between discovery and the lock. Both feeders decided,
      the next match pending; P stopped after its read of all matches; then a
      re-decision of one feeder's winner commits. No application path rewrites
      a decided match: the change is the operator's re-decision by SQL, the
      class of migration 444. Required: P seats the feeder's new winner.
  3P  The match itself changes between discovery and the lock. A pending match
      with both seats filled and no prerequisites (the shape the activation at
      a tournament's start handles); P stopped after its read of all matches;
      then an operator change of its second seat commits. Required: the series
      P makes is for the seat as it now stands.
  1F  A feeder is deleted between P's read of all matches and the lock.
      Required: the visit declines, nothing is written for the match, and one
      line names the match and the missing feeder.
  R1  The legacy one-prerequisite LB bye. P stopped after its read of all
      matches; a pass repairs the row and commits, a second pass resolves it
      and commits. Required: P does not put the row back to 'pending'.
  S1  The scheduled flip. P stopped after the flip's read of the scheduled
      matches; another transaction ends the match (forfeit) and commits.
      Required: P does not put it to 'ready'.
  S2  A due scheduled match whose row another transaction holds. Required: P
      returns without a wait, ran the flip's lock statement and got no row,
      and the match stays 'scheduled'.
  S3  The flip's second look at the locked row. P stopped after the flip's
      read of the scheduled matches (the break over at that read); another
      session moves scheduled_ready_at one hour ahead and commits. Required:
      the match stays 'scheduled' with its new time, and no ready notice is
      enqueued.
  R2  A legacy one-prerequisite LB bye whose row another transaction holds.
      Required: P returns without a wait, ran the repair's lock statement
      and got no row, and the row is still 'bye_auto' after P commits.
  6S  A signup row held FOR UPDATE by another transaction, its account
      removed; the dependent match PREFILLED with the seats the pass resolves
      (so the visit writes no seat). Required: P reaches the decline without
      a wait and returns, ran the signup's lock statement and got no row,
      printed one line naming the signup and the match as held; the seats
      are unchanged, the match is pending, `forfeited` is not set.
  6N  As 6S with EMPTY seats and the holder in FOR NO KEY UPDATE (what a
      transaction holds after it updated the signup row): the seat write's
      foreign-key check (FOR KEY SHARE) passes it, the signup's lock
      statement gets no row. Required: as 6S, and the seats are empty in
      the database.
  6B  Both accounts of the match removed; the first seat's signup row is
      free, the second's is held FOR NO KEY UPDATE, so the visit has already
      set `forfeited` on the first when it declines at the second. Required:
      P returns without a wait; neither signup is forfeited and the match is
      pending; the first signup's row can be locked NOWAIT while P's
      transaction is open; no signup object that P loaded is left expired;
      and the next pass, with nothing held, forfeits both and ends the match
      as a double forfeit without a series.
  7R  A visit that declines after its lock (the missing-seat exit). Required:
      a third session can lock that match NOWAIT while P's transaction is
      still open.
  7X  As 7R, and the declined match is a feeder of a later pending match that
      P visits after it in the same pass (P's read of the pending matches is
      handed back in that order). Required: as 7R; P returns without an
      error (a read that needs IO in the async session raises); and no match
      object in P's session is left expired. Recorded, not required: whether
      the declined match was seen expired before a later statement of P
      (whether the savepoint rollback expired it).
  5T  The tournament is closed (status committed) between P's read of all
      matches and the lock. Required: the match is not activated.
  2K  Another transaction holds FOR KEY SHARE on the match. Required: P
      returns and activates it.
  3A  A feeder's winner is re-decided right after P's lock statement on the
      match has returned. Required: P seats the new winner.
  3R  A feeder is opened again (no winner, not terminal) between P's read of
      all matches and the lock. Required: the match is not activated.
  3Q  The match's own prerequisite roles change between P's read of all
      matches and the lock. Required: the seats follow the new roles.

  4W  The opening waits for the pair: another transaction holds the pair's key
      (main._DC_PAIR_LOCK_KEY_SQL, as a leave report of the pair does) while P
      opens their match, once with a start time and once without. Required: P
      was seen waiting, and started_at and the deadline count from behind the
      wait, not from the start of the pass.

The lock is given back on every decline route. S3, R1, 5T, 1F, 3R, 6S and
6N run P with its transaction held open after the pass and with a second
stop: just after the reload a declined visit runs (`after_reload`: an
unlocked match read with populate_existing whose only bound value is the
match id for the flip, the tournament id for the repair and the loop; none
of the pass's first reads carries populate_existing). While P is stopped
there, a third session takes the declined match row FOR NO KEY UPDATE
NOWAIT; `at` says whether P reached that reload or returned without it
(test_the_decline_gives_the_match_lock_back).

The wanted verdict of every test on the code before the fix, the first fix
and the mend, and the planted defects with the case each turns red, are
written down in the change's own papers.

Runs on the Linux test seats only, never on the VM seat.
"""
import asyncio
import contextlib
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.normpath(os.path.join(HERE, "..", "api"))
for _p in (API, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pytest  # noqa: E402
from sqlalchemy import inspect as sa_inspect, select, text  # noqa: E402
from sqlalchemy.sql import visitors  # noqa: E402
from sqlalchemy.sql.elements import BindParameter  # noqa: E402
from sqlalchemy.sql.selectable import Select  # noqa: E402

import main  # noqa: E402,F401  (inv_pg's Env patches main's seams)
import tournaments  # noqa: E402
from models import (RankedSeries, Tournament, TournamentMatch,  # noqa: E402
                    TournamentSignup)
from test_ban_record_tournament_rows_pg import _remove  # noqa: E402

# The bound on every wait of a case: reaching a stop point, a worker's return,
# the observation of a return or a wait. A bound, never a sleep the result
# depends on.
REACH_S = 30.0
POLL_S = 0.02


# -- statements ---------------------------------------------------------------

def _binds(statement):
    where = getattr(statement, "whereclause", None)
    if where is None:
        return []
    return [n.value for n in visitors.iterate(where) if isinstance(n, BindParameter)]


def _entity(statement):
    try:
        return statement.column_descriptions[0].get("entity")
    except Exception:
        return None


def _match_read(statement):
    """An unlocked ORM read of TournamentMatch entities."""
    if not isinstance(statement, Select) or statement._for_update_arg is not None:
        return False
    return _entity(statement) is TournamentMatch


def _locking_read(statement):
    """An ORM read with a row-lock clause."""
    return isinstance(statement, Select) and statement._for_update_arg is not None


def _populating(statement):
    """The statement carries execution option populate_existing."""
    opts = getattr(statement, "_execution_options", None) or {}
    return bool(dict(opts).get("populate_existing"))


def after_pending_read(tid):
    """The pass's read of the tournament's pending matches (tournaments.py,
    `pending = ...` in _activate_ready_matches)."""
    return lambda st: (_match_read(st) and "pending" in _binds(st)
                       and tid in _binds(st))


def after_all_read(tid):
    """The pass's read of all the tournament's matches (`by_id = ...`): the
    unlocked match read without populate_existing whose only bound value is
    the tournament id."""
    return lambda st: _match_read(st) and not _populating(st) and _binds(st) == [tid]


def after_reload(x):
    """The reload after a declined visit (tournaments._reload_matches): an
    unlocked match read WITH populate_existing whose only bound value is `x`
    -- the match id after a flip's decline, the tournament id after a
    repair's or the loop's decline (_after_decline). The pass's first reads
    (scheduled, pending, all) carry no populate_existing, and the feeder
    re-read's one bound value is a list."""
    return lambda st: _match_read(st) and _populating(st) and _binds(st) == [x]


def after_scheduled_read(tid):
    """The scheduled flip's read of the tournament's scheduled matches."""
    return lambda st: (_match_read(st) and "scheduled" in _binds(st)
                       and tid in _binds(st))


def after_lock(mid):
    """A locking read of one match: the pass's lock statement on `mid`."""
    return lambda st: (_locking_read(st) and _entity(st) is TournamentMatch
                       and mid in _binds(st))


def _expired_ids(db, cls=TournamentMatch):
    """The ids of the `cls` objects in the session whose attributes are
    expired: reading one of them needs IO. Reads the identity map only, which
    holds its objects weakly: after the pass has returned it lists only what
    something else still refers to (_Stopped's `keep`)."""
    out = []
    for obj in list(db.sync_session.identity_map.values()):
        if isinstance(obj, cls):
            st = sa_inspect(obj)
            if st.expired_attributes:
                out.append(str(st.identity[0]) if st.identity else "?")
    return sorted(out)


# -- P's session ----------------------------------------------------------------

class _Seen:
    """A locking read's result: records whether scalar_one_or_none got a row."""

    def __init__(self, result, log, entry):
        self._r = result
        self._log = log
        self._entry = entry

    def scalar_one_or_none(self):
        v = self._r.scalar_one_or_none()
        self._log.append(dict(self._entry, row=v is not None))
        return v

    def __getattr__(self, name):
        return getattr(self._r, name)


class _Ordered:
    """The pending read's result with the named ids first, the rest after in
    the order the database gave them."""

    def __init__(self, result, first):
        rank = {mid: i for i, mid in enumerate(first)}
        self._rows = sorted(result.scalars().all(),
                            key=lambda o: rank.get(sa_inspect(o).identity[0], len(rank)))

    def scalars(self):
        return self

    def all(self):
        return list(self._rows)


class _Stopped:
    """P's session. Everything is the real session's except execute, which
    stops once, after the first statement `after` accepts has returned, until
    `go` is set, and then (or from the start when there is no `after`) once
    more after the first statement `then` accepts, until `go2` is set;
    records every locking read (its entity, bound values and whether it got
    a row); hands the pending read back with `first` first; before each
    statement, notes which `probe` match ids are expired; and, with `keep`,
    refers to every object the session loaded, so that the identity map still
    lists it after the pass has returned."""

    def __init__(self, real, after=None, first=(), probe=(), then=None, keep=False):
        self._real = real
        self._kept = {} if keep else None
        self._after = after
        self._spent = False
        self._then = then
        self._spent2 = False
        self._first = list(first)
        self._probe = {str(x) for x in probe}
        self.reached = asyncio.Event()
        self.go = asyncio.Event()
        self.reached2 = asyncio.Event()
        self.go2 = asyncio.Event()
        self.ran = asyncio.Event()
        self.release = asyncio.Event()
        self.locks = []
        self.expired_seen = set()

    def __getattr__(self, name):
        return getattr(self._real, name)

    async def execute(self, statement, *args, **kw):
        if self._probe:
            self.expired_seen |= self._probe & set(_expired_ids(self._real))
        result = await self._real.execute(statement, *args, **kw)
        if self._kept is not None:
            for obj in list(self._real.sync_session.identity_map.values()):
                self._kept[id(obj)] = obj
        if _locking_read(statement):
            ent = _entity(statement)
            result = _Seen(result, self.locks, {
                "entity": getattr(ent, "__name__", str(ent)),
                "binds": [str(b) for b in _binds(statement)]})
        elif self._first and _match_read(statement) and "pending" in _binds(statement):
            result = _Ordered(result, self._first)
        if self._after is not None and not self._spent and self._after(statement):
            self._spent = True
            self.reached.set()
            await self.go.wait()
        elif (self._then is not None and not self._spent2
              and (self._after is None or self._spent) and self._then(statement)):
            self._spent2 = True
            self.reached2.set()
            await self.go2.wait()
        return result


def _start(env, fn, after=None, hold=False, first=(), probe=(), then=None, keep=False):
    """fn(db) in a session of its own, as a task, beside its _Stopped wrapper.
    `ran` is set once fn has returned. With `hold`, the transaction then stays
    open until `release` is set; then it commits."""
    db = env.sm()
    w = _Stopped(db, after, first=first, probe=probe, then=then, keep=keep)

    async def body():
        try:
            await fn(w)
            w.ran.set()
            if hold:
                await w.release.wait()
            await db.commit()
        except BaseException:
            await db.rollback()
            raise
        finally:
            await db.close()
    return w, asyncio.ensure_future(body())


async def _reach(stopped, task):
    waiter = asyncio.ensure_future(stopped.reached.wait())
    try:
        done, _ = await asyncio.wait({task, waiter}, timeout=REACH_S,
                                     return_when=asyncio.FIRST_COMPLETED)
    finally:
        if not waiter.done():
            waiter.cancel()
            await asyncio.gather(waiter, return_exceptions=True)
    if not stopped.reached.is_set():
        if task in done:
            task.result()
        raise AssertionError("P did not reach its stop point")


async def _bounded(task):
    """The task's end, within REACH_S; its exception, if it raised."""
    done, _ = await asyncio.wait({task}, timeout=REACH_S)
    if task not in done:
        raise AssertionError("P did not finish within %ss" % REACH_S)
    task.result()


async def _ran_or_waited(env, w, task, blocker_pid=None, stop=None):
    """What P did first: 'reload' (the event `stop` was set: P is stopped at
    its second stop), 'ran' (fn returned), 'waited' (a backend was seen
    waiting on blocker_pid's locks), 'raised: ...' (the task ended without
    returning) or 'timeout' (none of these within REACH_S)."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + REACH_S
    while True:
        if stop is not None and stop.is_set():
            return "reload"
        if w.ran.is_set():
            return "ran"
        if task.done():
            if task.cancelled():
                return "raised: cancelled"
            exc = task.exception()
            return "raised: %s: %s" % (type(exc).__name__, str(exc)[:300])
        if blocker_pid is not None and await env.conn.fetchval(
                "SELECT count(*) FROM pg_stat_activity WHERE $1 = ANY(pg_blocking_pids(pid))",
                blocker_pid):
            return "waited"
        if loop.time() > deadline:
            return "timeout"
        await asyncio.sleep(POLL_S)


async def _settle(w, task):
    """Lets the worker go on, waits for it within REACH_S, cancels it if it
    is still running, and awaits it. For a case's `finally`, after the case
    has released its holders."""
    if w is not None:
        w.go.set()
        w.go2.set()
        w.release.set()
    if task is None:
        return
    if not task.done():
        await asyncio.wait({task}, timeout=REACH_S)
    if not task.done():
        task.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def _hold(env, sql, *args):
    """Another transaction that holds a row: a side connection inside BEGIN
    that has run `sql`. Returns the connection and its backend pid."""
    conn = await env.side()
    await conn.execute("BEGIN")
    await conn.fetch(sql, *args)
    return conn, await conn.fetchval("SELECT pg_backend_pid()")


async def _let_go(conn):
    if conn is None or conn.is_closed():
        return
    try:
        await conn.execute("ROLLBACK")
    except Exception:
        pass


async def _nowait(env, mid, table="tournament_matches"):
    """A third session tries the row (a match's, unless `table` names
    another table) FOR NO KEY UPDATE NOWAIT (the
    strength of the pass's own lock statement): 'locked', 'no row' when the
    row is gone, or the refusal's SQLSTATE (55P03 when another transaction
    holds the row in a conflicting mode)."""
    conn = await env.side()
    try:
        await conn.execute("BEGIN")
        try:
            got = await conn.fetchval(
                "SELECT 1 FROM %s WHERE id = $1 FOR NO KEY UPDATE NOWAIT" % table, mid)
            return "locked" if got == 1 else "no row"
        except Exception as e:
            return getattr(e, "sqlstate", None) or type(e).__name__
    finally:
        await _let_go(conn)
        await conn.close()


async def _at_decline(env, w, task, mid, blocker_pid=None):
    """For a case whose visit must decline and give its match lock back; P
    started with `hold` and `then=after_reload(...)`. Waits for what P does
    first: 'reload' (stopped just after the reload that follows a decline),
    'ran' (returned without that reload), 'waited' (on blocker_pid), 'raised:
    ...' or 'timeout'. On 'reload' or 'ran' P's transaction is open, and a
    third session tries the declined row NOWAIT. Then lets P go on past its
    second stop. Returns (at, nowait)."""
    at = await _ran_or_waited(env, w, task, blocker_pid, stop=w.reached2)
    nowait = await _nowait(env, mid) if at in ("reload", "ran") else None
    w.go2.set()
    return at, nowait


@contextlib.contextmanager
def _printed():
    """The lines tournaments.py prints while the block runs (also printed)."""
    lines = []
    real = print

    def rec(*a, **k):
        lines.append(" ".join(str(x) for x in a))
        real(*a, **k)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(tournaments, "print", rec, raising=False)
        yield lines


def _pass(tid):
    return lambda db: tournaments._activate_ready_matches(db, tid)


# -- seeding ------------------------------------------------------------------

async def _tournament(env, kind="async"):
    # one active tournament per kind (uniq_tournaments_active_per_kind): the
    # previous case's is closed first
    await env.conn.execute(
        "UPDATE tournaments SET status = 'completed' WHERE kind = $1"
        " AND status IN ('voting', 'locked', 'running')", kind)
    now = datetime.now(timezone.utc)
    tid = uuid.uuid4()
    async with env.sm() as db:
        db.add(Tournament(id=tid, kind=kind, status="running", format="single_elim_bo3",
                          default_start_ts=now, lock_at=now, min_players=2, max_players=4))
        await db.commit()
    return tid


async def _signups(env, tid, players):
    ids = [uuid.uuid4() for _ in players]
    async with env.sm() as db:
        for sid, p in zip(ids, players):
            db.add(TournamentSignup(id=sid, tournament_id=tid, player_id=p.id))
        await db.commit()
    return ids


async def _series(env, tid, p, q, winner=None):
    sid = uuid.uuid4()
    async with env.sm() as db:
        db.add(RankedSeries(
            id=sid, player1_id=p.id, player2_id=q.id,
            p1_series_wins=2 if winner is p else 0, p2_series_wins=2 if winner is q else 0,
            status="completed" if winner is not None else "active",
            winner_id=winner.id if winner is not None else None,
            completed_at=datetime.now(timezone.utc) if winner is not None else None,
            tournament_id=tid, is_tournament=True))
        await db.commit()
    return sid


async def _match(env, tid, rnd, slot, status, s1=None, s2=None, prereqs=(), winner=None,
                 series=None, side="W", roles=None, is_bye=False, **cols):
    mid = uuid.uuid4()
    async with env.sm() as db:
        db.add(TournamentMatch(
            id=mid, tournament_id=tid, round=rnd, bracket_side=side, slot_idx=slot,
            p1_signup_id=s1, p2_signup_id=s2,
            prereq_match_ids=list(prereqs),
            prereq_roles=list(roles) if roles is not None else ["W"] * len(prereqs),
            is_bye=is_bye, status=status, winner_signup_id=winner, series_id=series,
            ended_at=datetime.now(timezone.utc) if winner is not None else None,
            early_ok_signup_ids=[], **cols))
        await db.commit()
    return mid


async def _bracket(env, f_decided):
    """Four entrants a, b (feeder F), c, d (feeder M); M decided for c; F
    decided for a when `f_decided`, else ready with its series completed for a
    (the report committed, the advance not yet run); NX pending, fed by the
    winners of F and M."""
    a, b, c, d = await env.players(4)
    tid = await _tournament(env)
    sa, sb, sc, sd = await _signups(env, tid, (a, b, c, d))
    sf = await _series(env, tid, a, b, winner=a)
    sm = await _series(env, tid, c, d, winner=c)
    f = await _match(env, tid, 1, 0, "completed" if f_decided else "ready", sa, sb,
                     winner=sa if f_decided else None, series=sf)
    m = await _match(env, tid, 1, 1, "completed", sc, sd, winner=sc, series=sm)
    nx = await _match(env, tid, 2, 0, "pending", prereqs=(f, m))
    return {"tid": tid, "players": (a, b, c, d), "sigs": (sa, sb, sc, sd),
            "sf": sf, "f": f, "m": m, "nx": nx}


# -- reading ------------------------------------------------------------------

async def _state(env, tid, mid, pair):
    """The committed state, read on the case's own connection."""
    row = await env.conn.fetchrow(
        "SELECT status, series_id, p1_signup_id, p2_signup_id FROM tournament_matches"
        " WHERE id = $1", mid)
    pair_ids = sorted(str(p.id) for p in pair)
    rows = await env.conn.fetch(
        "SELECT id, player1_id, player2_id FROM ranked_series"
        " WHERE tournament_id = $1 AND is_tournament", tid)
    pair_series = [r for r in rows
                   if sorted((str(r["player1_id"]), str(r["player2_id"]))) == pair_ids]
    orphans = await env.conn.fetchval(
        "SELECT count(*) FROM ranked_series rs WHERE rs.tournament_id = $1 AND rs.is_tournament"
        " AND NOT EXISTS (SELECT 1 FROM tournament_matches tm WHERE tm.series_id = rs.id)", tid)
    series_p2 = None
    if row["series_id"] is not None:
        series_p2 = await env.conn.fetchval(
            "SELECT player2_id FROM ranked_series WHERE id = $1", row["series_id"])
    return {"status": row["status"], "series_id": row["series_id"],
            "p1": row["p1_signup_id"], "p2": row["p2_signup_id"],
            "pair_series": len(pair_series), "orphans": orphans, "series_p2": series_p2}


async def _row(env, mid):
    """One match row as committed (None when it is gone)."""
    r = await env.conn.fetchrow(
        "SELECT status, winner_signup_id AS winner, ended_at IS NOT NULL AS ended, is_bye,"
        " series_id FROM tournament_matches WHERE id = $1", mid)
    return dict(r) if r is not None else None


async def _ready_notices(env, tid):
    """The committed 'match_ready' notice rows of the tournament
    (tournaments._enqueue_match_ready_notices)."""
    return await env.conn.fetchval(
        "SELECT count(*) FROM tournament_notices WHERE tournament_id = $1"
        " AND notice_type = 'match_ready'", tid)


def _lock_got_no_row(locks, entity, mid):
    return any(lk["entity"] == entity and str(mid) in lk["binds"] and lk["row"] is False
               for lk in locks)


# -- the cases ----------------------------------------------------------------

async def _advance(db, series_id):
    await tournaments.advance_tournament_match(db, series_id)


async def case_1(env):
    """The finding's order: the pass stops after its pending read, the last
    feeder's advance activates the match and commits, the pass goes on."""
    b = await _bracket(env, f_decided=False)
    tid, nx = b["tid"], b["nx"]
    stopped = task = None
    try:
        stopped, task = _start(env, _pass(tid), after_pending_read(tid))
        await _reach(stopped, task)
        async with env.sm() as db:
            await _advance(db, b["sf"])
            await db.commit()
        a_series = (await _state(env, tid, nx, (b["players"][0], b["players"][2])))["series_id"]
        stopped.go.set()
        await _bounded(task)
        final = await _state(env, tid, nx, (b["players"][0], b["players"][2]))
        return {"a_series": a_series, "final": final}
    finally:
        await _settle(stopped, task)


async def case_1m(env):
    """The mirror: the advance of an unrelated match stops inside its own pass
    after the pending read; a tick pass activates the match and commits."""
    b = await _bracket(env, f_decided=True)
    tid, nx = b["tid"], b["nx"]
    e, g_ = await env.players(2)
    se, sg = await _signups(env, tid, (e, g_))
    s_g = await _series(env, tid, e, g_, winner=e)
    await _match(env, tid, 1, 2, "ready", se, sg, series=s_g)
    stopped = task = None
    try:
        stopped, task = _start(env, lambda db: _advance(db, s_g), after_pending_read(tid))
        await _reach(stopped, task)
        async with env.sm() as db:
            await tournaments._activate_ready_matches(db, tid)
            await db.commit()
        a_series = (await _state(env, tid, nx, (b["players"][0], b["players"][2])))["series_id"]
        stopped.go.set()
        await _bounded(task)
        final = await _state(env, tid, nx, (b["players"][0], b["players"][2]))
        return {"a_series": a_series, "final": final}
    finally:
        await _settle(stopped, task)


async def case_2(env):
    """In flight: A has written the match and flushed, not committed; P runs.
    P's return, or P seen waiting on A, whichever comes first; and P's own
    record of its lock statement on the match."""
    b = await _bracket(env, f_decided=True)
    tid, nx = b["tid"], b["nx"]
    pair = (b["players"][0], b["players"][2])
    db_a = env.sm()
    a_open = True
    w = task = None
    try:
        await tournaments._activate_ready_matches(db_a, tid)
        await db_a.flush()
        a_series = (await db_a.execute(
            select(TournamentMatch.series_id).where(TournamentMatch.id == nx))).scalar_one()
        a_pid = (await db_a.execute(text("SELECT pg_backend_pid()"))).scalar_one()
        with _printed() as lines:
            w, task = _start(env, _pass(tid))
            outcome = await _ran_or_waited(env, w, task, a_pid)
            if outcome == "ran":
                await _bounded(task)
            while_open = await _state(env, tid, nx, pair)
            await db_a.commit()
            a_open = False
            await _bounded(task)
        final = await _state(env, tid, nx, pair)
        named = [ln for ln in lines if str(nx) in ln]
        held = [ln for ln in named if "held by another transaction" in ln]
        return {"a_series": a_series, "outcome": outcome,
                "returned_while_open": outcome == "ran", "nx": str(nx),
                "locks": list(w.locks), "while_open": while_open, "final": final,
                "named": named, "held": held}
    finally:
        if a_open:
            try:
                await db_a.rollback()
            except Exception:
                pass
        await db_a.close()
        await _settle(w, task)


async def case_3(env):
    """A feeder's winner is re-decided between the pass's discovery and its
    lock."""
    b = await _bracket(env, f_decided=True)
    tid, nx = b["tid"], b["nx"]
    sd = b["sigs"][3]
    stopped = task = None
    try:
        stopped, task = _start(env, _pass(tid), after_all_read(tid))
        await _reach(stopped, task)
        await env.conn.execute(
            "UPDATE tournament_matches SET winner_signup_id = $1 WHERE id = $2", sd, b["m"])
        stopped.go.set()
        await _bounded(task)
        final = await _state(env, tid, nx, (b["players"][0], b["players"][3]))
        return {"new_winner": sd, "new_player": b["players"][3].id, "final": final}
    finally:
        await _settle(stopped, task)


async def case_3p(env):
    """A pending match's own seat changes between the pass's discovery and its
    lock."""
    a, b_, c = await env.players(3)
    tid = await _tournament(env)
    sa, sb, sc = await _signups(env, tid, (a, b_, c))
    mid = await _match(env, tid, 1, 0, "pending", sa, sb)
    stopped = task = None
    try:
        stopped, task = _start(env, _pass(tid), after_all_read(tid))
        await _reach(stopped, task)
        await env.conn.execute(
            "UPDATE tournament_matches SET p2_signup_id = $1 WHERE id = $2", sc, mid)
        stopped.go.set()
        await _bounded(task)
        final = await _state(env, tid, mid, (a, c))
        return {"new_seat": sc, "new_player": c.id, "final": final}
    finally:
        await _settle(stopped, task)


async def case_1f(env):
    """A decided feeder is deleted between the pass's read of all matches and
    its lock on the dependent match."""
    b = await _bracket(env, f_decided=True)
    tid, nx, gone = b["tid"], b["nx"], b["m"]
    w = task = None
    try:
        with _printed() as lines:
            w, task = _start(env, _pass(tid), after_all_read(tid), hold=True,
                             then=after_reload(tid))
            await _reach(w, task)
            await env.conn.execute("DELETE FROM tournament_matches WHERE id = $1", gone)
            w.go.set()
            at, nowait = await _at_decline(env, w, task, nx)
            w.release.set()
            await _bounded(task)
        final = await _state(env, tid, nx, (b["players"][0], b["players"][2]))
        named = [ln for ln in lines if str(nx) in ln and str(gone) in ln]
        return {"nx": str(nx), "deleted": str(gone), "final": final, "named": named,
                "at": at, "nowait": nowait, "locks": list(w.locks)}
    finally:
        await _settle(w, task)


async def case_r1(env):
    """The legacy one-prerequisite LB bye: P stopped after its read of all
    matches; one pass repairs the row and commits, a second resolves it and
    commits; P goes on."""
    a, b_, c, d = await env.players(4)
    tid = await _tournament(env)
    sa, sb, sc, sd = await _signups(env, tid, (a, b_, c, d))
    s1 = await _series(env, tid, a, b_, winner=a)
    w1 = await _match(env, tid, 1, 0, "completed", sa, sb, winner=sa, series=s1)
    # Another pending row, never ready in this case: a pass that finds no
    # pending match returns before its repair.
    rdy = await _match(env, tid, 1, 1, "ready", sc, sd)
    await _match(env, tid, 2, 1, "pending", prereqs=(rdy,))
    lb = await _match(env, tid, 1, 0, "bye_auto", side="L", prereqs=(w1,), roles=["L"],
                      is_bye=True)
    w = task = None
    try:
        w, task = _start(env, _pass(tid), after_all_read(tid), hold=True,
                         then=after_reload(tid))
        await _reach(w, task)
        after = []
        for _ in range(2):
            async with env.sm() as db:
                await tournaments._activate_ready_matches(db, tid)
                await db.commit()
            after.append(await _row(env, lb))
        w.go.set()
        at, nowait = await _at_decline(env, w, task, lb)
        w.release.set()
        await _bounded(task)
        final = await _row(env, lb)
        return {"lb": str(lb), "survivor": sb, "after_repair": after[0],
                "after_resolve": after[1], "final": final, "at": at, "nowait": nowait,
                "locks": list(w.locks)}
    finally:
        await _settle(w, task)


async def case_r2(env):
    """The legacy one-prerequisite LB bye's row held by another transaction:
    the repair skips it without a wait."""
    a, b_, c, d = await env.players(4)
    tid = await _tournament(env)
    sa, sb, sc, sd = await _signups(env, tid, (a, b_, c, d))
    s1 = await _series(env, tid, a, b_, winner=a)
    w1 = await _match(env, tid, 1, 0, "completed", sa, sb, winner=sa, series=s1)
    # As in R1: a pending row that is never ready, so the pass reaches its
    # repair.
    rdy = await _match(env, tid, 1, 1, "ready", sc, sd)
    await _match(env, tid, 2, 1, "pending", prereqs=(rdy,))
    lb = await _match(env, tid, 1, 0, "bye_auto", side="L", prereqs=(w1,), roles=["L"],
                      is_bye=True)
    holder = w = task = None
    try:
        holder, hpid = await _hold(
            env, "SELECT id FROM tournament_matches WHERE id = $1 FOR UPDATE", lb)
        w, task = _start(env, _pass(tid), hold=True)
        outcome = await _ran_or_waited(env, w, task, hpid)
        while_open = await _row(env, lb)
        w.release.set()
        await _let_go(holder)
        await _bounded(task)
        final = await _row(env, lb)
        return {"lb": str(lb), "outcome": outcome, "while_open": while_open,
                "final": final, "locks": list(w.locks)}
    finally:
        await _let_go(holder)
        await _settle(w, task)


async def _scheduled(env):
    """A due scheduled match (its break over a minute ago), both seats."""
    a, b_ = await env.players(2)
    tid = await _tournament(env)
    sa, sb = await _signups(env, tid, (a, b_))
    mid = await _match(env, tid, 1, 0, "scheduled", sa, sb,
                       scheduled_ready_at=datetime.now(timezone.utc) - timedelta(minutes=1))
    return tid, mid, sa


async def case_s1(env):
    """The flip: the match is ended by another transaction after the flip's
    read."""
    tid, mid, sa = await _scheduled(env)
    w = task = None
    try:
        w, task = _start(env, _pass(tid), after_scheduled_read(tid))
        await _reach(w, task)
        await env.conn.execute(
            "UPDATE tournament_matches SET status = 'forfeit', winner_signup_id = $1,"
            " ended_at = NOW() WHERE id = $2", sa, mid)
        w.go.set()
        await _bounded(task)
        return {"mid": str(mid), "final": await _row(env, mid), "locks": list(w.locks)}
    finally:
        await _settle(w, task)


async def case_s2(env):
    """The flip: the due match's row is held by another transaction."""
    tid, mid, _ = await _scheduled(env)
    holder = w = task = None
    try:
        holder, hpid = await _hold(
            env, "SELECT id FROM tournament_matches WHERE id = $1 FOR UPDATE", mid)
        w, task = _start(env, _pass(tid))
        outcome = await _ran_or_waited(env, w, task, hpid)
        if outcome == "ran":
            await _bounded(task)
        while_open = await _row(env, mid)
        return {"mid": str(mid), "outcome": outcome, "while_open": while_open,
                "locks": list(w.locks)}
    finally:
        await _let_go(holder)
        await _settle(w, task)


async def case_s3(env):
    """The flip's second look: the break is over at the flip's read; another
    session moves scheduled_ready_at one hour ahead and commits before the
    flip locks the row."""
    tid, mid, _ = await _scheduled(env)
    w = task = None
    try:
        w, task = _start(env, _pass(tid), after_scheduled_read(tid), hold=True,
                         then=after_reload(mid))
        await _reach(w, task)
        await env.conn.execute(
            "UPDATE tournament_matches SET scheduled_ready_at = NOW() + INTERVAL '1 hour'"
            " WHERE id = $1", mid)
        w.go.set()
        at, nowait = await _at_decline(env, w, task, mid)
        w.release.set()
        await _bounded(task)
        still_later = await env.conn.fetchval(
            "SELECT scheduled_ready_at > NOW() FROM tournament_matches WHERE id = $1", mid)
        return {"mid": str(mid), "at": at, "nowait": nowait, "final": await _row(env, mid),
                "still_later": still_later, "ready_notices": await _ready_notices(env, tid),
                "locks": list(w.locks)}
    finally:
        await _settle(w, task)


async def _held_signup(env, prefill, mode):
    """6S and 6N: the dependent match NX (prefilled with the seats the pass
    resolves when `prefill`), the player of signup sa (NX's first seat)
    removed, and sa held in `mode` by another transaction while P runs
    with its transaction held open and a stop after the decline's reload."""
    b = await _bracket(env, f_decided=True)
    tid, nx = b["tid"], b["nx"]
    a, c = b["players"][0], b["players"][2]
    sa, sc = b["sigs"][0], b["sigs"][2]
    if prefill:
        await env.conn.execute(
            "UPDATE tournament_matches SET p1_signup_id = $1, p2_signup_id = $2 WHERE id = $3",
            sa, sc, nx)
    await _remove(env, a)
    holder = w = task = None
    try:
        holder, hpid = await _hold(
            env, "SELECT id FROM tournament_signups WHERE id = $1 FOR %s" % mode, sa)
        with _printed() as lines:
            w, task = _start(env, _pass(tid), hold=True, then=after_reload(tid))
            at, nowait = await _at_decline(env, w, task, nx, hpid)
            returned = await _ran_or_waited(env, w, task, hpid)
            w.release.set()
            await _let_go(holder)
            await _bounded(task)
        final = await _state(env, tid, nx, (a, c))
        forfeited = await env.conn.fetchval(
            "SELECT forfeited FROM tournament_signups WHERE id = $1", sa)
        held = [ln for ln in lines
                if str(sa) in ln and str(nx) in ln and "held by another transaction" in ln]
        return {"nx": str(nx), "sig": str(sa), "seats": (sa, sc) if prefill else (None, None),
                "mode": mode, "at": at, "nowait": nowait, "returned": returned,
                "final": final, "forfeited": forfeited, "held": held, "locks": list(w.locks)}
    finally:
        await _let_go(holder)
        await _settle(w, task)


async def case_6s(env):
    """Prefilled seats, the signup held FOR UPDATE: the visit writes no seat,
    so nothing waits before the signup's lock statement."""
    return await _held_signup(env, True, "UPDATE")


async def case_6n(env):
    """Empty seats, the signup held FOR NO KEY UPDATE: the seat write's
    foreign-key check (FOR KEY SHARE) passes it; the signup's lock statement
    gets no row."""
    return await _held_signup(env, False, "NO KEY UPDATE")


async def case_6b(env):
    """Both accounts removed, the second one's signup row held: the visit
    has set `forfeited` on the first when it declines at the second."""
    b = await _bracket(env, f_decided=True)
    tid, nx = b["tid"], b["nx"]
    a, c = b["players"][0], b["players"][2]
    sa, sc = b["sigs"][0], b["sigs"][2]
    for p in (a, c):
        await _remove(env, p)

    async def flags():
        return [await env.conn.fetchval(
            "SELECT forfeited FROM tournament_signups WHERE id = $1", s) for s in (sa, sc)]
    holder = w = task = None
    try:
        holder, hpid = await _hold(
            env, "SELECT id FROM tournament_signups WHERE id = $1 FOR NO KEY UPDATE", sc)
        w, task = _start(env, _pass(tid), hold=True, keep=True)
        outcome = await _ran_or_waited(env, w, task, hpid)
        expired_after = (_expired_ids(w._real, TournamentSignup)
                         if outcome == "ran" else None)
        kept = (sorted(str(sa_inspect(o).identity[0]) for o in w._kept.values()
                       if isinstance(o, TournamentSignup)) if outcome == "ran" else None)
        first_free = await _nowait(env, sa, "tournament_signups") if outcome == "ran" else None
        w.release.set()
        await _let_go(holder)
        await _bounded(task)
        declined, flags_declined = await _state(env, tid, nx, (a, c)), await flags()
        async with env.sm() as db:
            await tournaments._activate_ready_matches(db, tid)
            await db.commit()
        final, flags_final = await _state(env, tid, nx, (a, c)), await flags()
        return {"nx": str(nx), "first": str(sa), "second": str(sc), "outcome": outcome,
                "expired_after": expired_after, "kept": kept, "first_free": first_free,
                "declined": declined, "flags_declined": flags_declined,
                "final": final, "flags_final": flags_final, "locks": list(w.locks)}
    finally:
        await _let_go(holder)
        await _settle(w, task)


async def _one_seat(env, tid, sig, rnd=1, slot=0):
    """A pending match with no prerequisites and only its first seat: its
    visit takes the lock and leaves by the missing-seat exit."""
    return await _match(env, tid, rnd, slot, "pending", sig, None)


async def case_7r(env):
    """A visit that declines after its lock (the missing-seat exit)."""
    a, = await env.players(1)
    tid = await _tournament(env)
    sa, = await _signups(env, tid, (a,))
    dm = await _one_seat(env, tid, sa)
    w = task = None
    try:
        w, task = _start(env, _pass(tid), hold=True)
        outcome = await _ran_or_waited(env, w, task)
        nowait = await _nowait(env, dm) if outcome == "ran" else None
        w.release.set()
        await _bounded(task)
        return {"dm": str(dm), "outcome": outcome, "nowait": nowait,
                "final": await _row(env, dm), "locks": list(w.locks)}
    finally:
        await _settle(w, task)


async def case_7x(env):
    """As 7R, and the declined match feeds a later pending match of the same
    pass (the pending read handed back with the declined match first)."""
    a, c, d = await env.players(3)
    tid = await _tournament(env)
    sa, sc, sd = await _signups(env, tid, (a, c, d))
    dm = await _one_seat(env, tid, sa)
    xm = await _match(env, tid, 1, 1, "completed", sc, sd, winner=sc)
    lm = await _match(env, tid, 2, 0, "pending", prereqs=(dm, xm))
    w = task = None
    try:
        w, task = _start(env, _pass(tid), hold=True, first=(dm, lm), probe=(dm,), keep=True)
        outcome = await _ran_or_waited(env, w, task)
        expired_after = _expired_ids(w._real) if outcome == "ran" else None
        kept = (sorted(str(sa_inspect(o).identity[0]) for o in w._kept.values()
                       if isinstance(o, TournamentMatch)) if outcome == "ran" else None)
        nowait = await _nowait(env, dm) if outcome == "ran" else None
        w.release.set()
        await _bounded(task)
        return {"dm": str(dm), "lm": str(lm), "outcome": outcome, "nowait": nowait,
                "expired_after": expired_after, "kept": kept,
                "dm_seen_expired": str(dm) in w.expired_seen,
                "final_dm": await _row(env, dm), "final_lm": await _row(env, lm),
                "locks": list(w.locks)}
    finally:
        await _settle(w, task)


async def case_5t(env):
    """The tournament is closed between the pass's read of all matches and
    its lock on the match."""
    b = await _bracket(env, f_decided=True)
    tid, nx = b["tid"], b["nx"]
    w = task = None
    try:
        w, task = _start(env, _pass(tid), after_all_read(tid), hold=True,
                         then=after_reload(tid))
        await _reach(w, task)
        await env.conn.execute("UPDATE tournaments SET status = 'completed' WHERE id = $1", tid)
        w.go.set()
        at, nowait = await _at_decline(env, w, task, nx)
        w.release.set()
        await _bounded(task)
        final = await _state(env, tid, nx, (b["players"][0], b["players"][2]))
        return {"nx": str(nx), "final": final, "at": at, "nowait": nowait,
                "locks": list(w.locks)}
    finally:
        await _settle(w, task)


async def case_2k(env):
    """Another transaction holds FOR KEY SHARE on the match."""
    b = await _bracket(env, f_decided=True)
    tid, nx = b["tid"], b["nx"]
    holder = w = task = None
    try:
        holder, hpid = await _hold(
            env, "SELECT id FROM tournament_matches WHERE id = $1 FOR KEY SHARE", nx)
        w, task = _start(env, _pass(tid))
        outcome = await _ran_or_waited(env, w, task, hpid)
        if outcome == "ran":
            await _bounded(task)
        final = await _state(env, tid, nx, (b["players"][0], b["players"][2]))
        return {"nx": str(nx), "outcome": outcome, "final": final, "locks": list(w.locks)}
    finally:
        await _let_go(holder)
        await _settle(w, task)


async def case_3a(env):
    """A feeder's winner is re-decided right after the pass's lock statement
    on the dependent match has returned."""
    b = await _bracket(env, f_decided=True)
    tid, nx = b["tid"], b["nx"]
    sd = b["sigs"][3]
    w = task = None
    try:
        w, task = _start(env, _pass(tid), after_lock(nx))
        await _reach(w, task)
        await env.conn.execute(
            "UPDATE tournament_matches SET winner_signup_id = $1 WHERE id = $2", sd, b["m"])
        w.go.set()
        await _bounded(task)
        final = await _state(env, tid, nx, (b["players"][0], b["players"][3]))
        return {"new_winner": sd, "new_player": b["players"][3].id, "final": final,
                "locks": list(w.locks)}
    finally:
        await _settle(w, task)


async def case_3r(env):
    """A feeder is opened again between the pass's read of all matches and
    its lock on the dependent match."""
    b = await _bracket(env, f_decided=True)
    tid, nx = b["tid"], b["nx"]
    w = task = None
    try:
        w, task = _start(env, _pass(tid), after_all_read(tid), hold=True,
                         then=after_reload(tid))
        await _reach(w, task)
        await env.conn.execute(
            "UPDATE tournament_matches SET status = 'ready', winner_signup_id = NULL,"
            " ended_at = NULL WHERE id = $1", b["m"])
        w.go.set()
        at, nowait = await _at_decline(env, w, task, nx)
        w.release.set()
        await _bounded(task)
        final = await _state(env, tid, nx, (b["players"][0], b["players"][2]))
        return {"nx": str(nx), "final": final, "at": at, "nowait": nowait,
                "locks": list(w.locks)}
    finally:
        await _settle(w, task)


async def case_3q(env):
    """The match's own prerequisite roles change between the pass's read of
    all matches and its lock: the second seat becomes M's loser."""
    b = await _bracket(env, f_decided=True)
    tid, nx = b["tid"], b["nx"]
    w = task = None
    try:
        w, task = _start(env, _pass(tid), after_all_read(tid))
        await _reach(w, task)
        await env.conn.execute(
            "UPDATE tournament_matches SET prereq_roles = $1 WHERE id = $2", ["W", "L"], nx)
        w.go.set()
        await _bounded(task)
        final = await _state(env, tid, nx, (b["players"][0], b["players"][3]))
        return {"new_seat": b["sigs"][3], "new_player": b["players"][3].id, "final": final,
                "locks": list(w.locks)}
    finally:
        await _settle(w, task)


async def case_4w(env):
    """The pair's key is held until P was seen waiting for it. The time of the
    release is read by this process's clock, the one the pass dates by."""
    out = {}
    key = main._DC_PAIR_LOCK_KEY_SQL.replace(":a", "$1").replace(":b", "$2")
    for kind, length in (("sync", timedelta(seconds=2 * tournaments.MATCH_READY_GRACE_SECONDS)),
                         ("async", timedelta(days=tournaments.ASYNC_MATCH_DEADLINE_DAYS))):
        a, b_ = await env.players(2)
        tid = await _tournament(env, kind)
        sa, sb = await _signups(env, tid, (a, b_))
        mid = await _match(env, tid, 1, 0, "pending", sa, sb, photon_region="eu")
        holder = w = task = None
        try:
            holder, hpid = await _hold(
                env, "SELECT pg_advisory_xact_lock(%s)" % key, str(a.id), str(b_.id))
            w, task = _start(env, _pass(tid))
            outcome = await _ran_or_waited(env, w, task, hpid)
            let_go = datetime.now(timezone.utc)
            await _let_go(holder)
            await _bounded(task)
            m = await env.conn.fetchrow(
                "SELECT status, started_at, ready_deadline_at FROM tournament_matches"
                " WHERE id = $1", mid)
            out[kind] = {"outcome": outcome, "status": m["status"], "let_go": let_go,
                         "started_at": m["started_at"], "due": m["ready_deadline_at"],
                         "length": length}
        finally:
            await _let_go(holder)
            await _settle(w, task)
    return out


CASES = {"1": case_1, "1M": case_1m, "2": case_2, "3": case_3, "3P": case_3p,
         "1F": case_1f, "R1": case_r1, "R2": case_r2, "S1": case_s1, "S2": case_s2,
         "S3": case_s3, "6S": case_6s, "6N": case_6n, "6B": case_6b, "7R": case_7r, "7X": case_7x,
         "5T": case_5t, "2K": case_2k, "3A": case_3a, "3R": case_3r, "3Q": case_3q,
         "4W": case_4w}


async def _guard(coro):
    try:
        return await coro
    except Exception as e:   # recorded, so each test names its own failure
        return {"error": "%s: %s" % (type(e).__name__, str(e)[:400])}


@pytest.fixture(scope="module")
def got():
    from inv_pg import case
    out = {}

    async def body(env):
        for name, fn in CASES.items():
            out[name] = await _guard(fn(env))

    with pytest.MonkeyPatch.context() as mp:
        case(mp, body, prefix="tar")
    for k, v in out.items():
        print("[TAR] %s %r" % (k, v))
    return out


def _ok(r):
    assert "error" not in r, r
    return r


@pytest.mark.parametrize("name", ["1", "1M"])
def test_the_match_is_activated_once_against_a_committed_activation(got, name):
    r = _ok(got[name])
    assert r["a_series"] is not None, r
    assert r["final"]["series_id"] == r["a_series"], r
    assert r["final"]["pair_series"] == 1, r
    assert r["final"]["orphans"] == 0, r


def test_the_pass_skips_a_match_another_transaction_holds_without_waiting(got):
    r = _ok(got["2"])
    assert r["returned_while_open"] is True, r
    assert _lock_got_no_row(r["locks"], "TournamentMatch", r["nx"]), r
    assert r["while_open"]["status"] == "pending", r
    assert r["while_open"]["series_id"] is None, r
    assert r["while_open"]["pair_series"] == 0, r
    assert r["final"]["series_id"] == r["a_series"], r
    assert r["final"]["pair_series"] == 1, r
    assert r["final"]["orphans"] == 0, r
    assert len(r["held"]) == 1, r


def test_the_feeders_are_read_again_under_the_lock(got):
    r = _ok(got["3"])
    assert r["final"]["status"] == "ready", r
    assert r["final"]["p2"] == r["new_winner"], r
    assert r["final"]["series_p2"] == r["new_player"], r


def test_the_match_is_read_again_under_the_lock(got):
    r = _ok(got["3P"])
    assert r["final"]["status"] == "ready", r
    assert r["final"]["p2"] == r["new_seat"], r
    assert r["final"]["series_p2"] == r["new_player"], r


def test_a_feeder_missing_from_the_reread_declines_the_visit_and_is_named(got):
    r = _ok(got["1F"])
    assert r["final"]["status"] == "pending", r
    assert r["final"]["series_id"] is None, r
    assert r["final"]["p1"] is None and r["final"]["p2"] is None, r
    assert r["final"]["pair_series"] == 0, r
    assert len(r["named"]) == 1, r


def test_the_legacy_bye_repair_rechecks_the_locked_row(got):
    r = _ok(got["R1"])
    # the two other passes did what the case needs
    assert r["after_repair"]["status"] == "pending", r
    assert r["after_resolve"]["status"] == "bye_auto", r
    assert r["after_resolve"]["winner"] == r["survivor"], r
    # P did not put the row back
    assert r["final"]["status"] == "bye_auto", r
    assert r["final"]["winner"] == r["survivor"], r
    assert r["final"]["ended"] is True, r
    assert r["final"]["is_bye"] is True, r


def test_the_legacy_bye_repair_skips_a_held_row_without_waiting(got):
    r = _ok(got["R2"])
    assert r["outcome"] == "ran", r
    assert _lock_got_no_row(r["locks"], "TournamentMatch", r["lb"]), r
    assert r["while_open"]["status"] == "bye_auto", r
    assert r["final"]["status"] == "bye_auto", r


def test_the_flip_leaves_a_match_another_transaction_ended(got):
    r = _ok(got["S1"])
    assert r["final"]["status"] == "forfeit", r
    assert r["final"]["ended"] is True, r


def test_the_flip_skips_a_held_match_without_waiting(got):
    r = _ok(got["S2"])
    assert r["outcome"] == "ran", r
    assert _lock_got_no_row(r["locks"], "TournamentMatch", r["mid"]), r
    assert r["while_open"]["status"] == "scheduled", r


def test_the_flip_looks_again_at_the_locked_row(got):
    r = _ok(got["S3"])
    assert r["final"]["status"] == "scheduled", r
    assert r["still_later"] is True, r
    assert r["ready_notices"] == 0, r


@pytest.mark.parametrize("name", ["6S", "6N"])
def test_a_held_signup_row_declines_the_visit_without_a_wait(got, name):
    r = _ok(got[name])
    assert r["at"] == "reload", r
    assert r["returned"] == "ran", r
    assert _lock_got_no_row(r["locks"], "TournamentSignup", r["sig"]), r
    assert r["final"]["status"] == "pending", r
    assert r["final"]["series_id"] is None, r
    assert r["final"]["p1"] == r["seats"][0] and r["final"]["p2"] == r["seats"][1], r
    assert r["forfeited"] is False, r
    assert len(r["held"]) == 1, r


def test_a_decline_at_the_second_seat_takes_back_the_first_seats_forfeit(got):
    r = _ok(got["6B"])
    assert r["outcome"] == "ran", r
    assert _lock_got_no_row(r["locks"], "TournamentSignup", r["second"]), r
    assert any(lk["entity"] == "TournamentSignup" and r["first"] in lk["binds"] and lk["row"]
               for lk in r["locks"]), r   # the first seat was reached and locked
    assert r["first_free"] == "locked", r
    assert r["flags_declined"] == [False, False], r
    assert r["declined"]["status"] == "pending", r
    assert r["declined"]["p1"] is None and r["declined"]["p2"] is None, r
    assert r["first"] in r["kept"], r   # the next line looked at it
    assert r["expired_after"] == [], r
    assert r["flags_final"] == [True, True], r
    assert r["final"]["status"] == "double_forfeit", r
    assert r["final"]["series_id"] is None and r["final"]["pair_series"] == 0, r


@pytest.mark.parametrize("name", ["S3", "R1", "5T", "1F", "3R", "6S", "6N"])
def test_the_decline_gives_the_match_lock_back(got, name):
    r = _ok(got[name])
    assert r["nowait"] == "locked", r
    assert r["at"] == "reload", r


def test_a_declined_visit_gives_its_match_lock_back(got):
    r = _ok(got["7R"])
    assert r["outcome"] == "ran", r
    assert any(lk["entity"] == "TournamentMatch" and r["dm"] in lk["binds"] and lk["row"]
               for lk in r["locks"]), r   # the visit did lock it
    assert r["nowait"] == "locked", r
    assert r["final"]["status"] == "pending", r
    assert r["final"]["series_id"] is None, r


def test_a_declined_feeder_is_readable_by_a_later_visit_of_the_pass(got):
    r = _ok(got["7X"])
    assert r["outcome"] == "ran", r
    assert r["dm"] in r["kept"] and r["lm"] in r["kept"], r   # the next line looked at them
    assert r["expired_after"] == [], r
    assert r["nowait"] == "locked", r
    assert r["final_dm"]["status"] == "pending", r
    assert r["final_lm"]["status"] == "pending", r
    assert r["final_lm"]["series_id"] is None, r


def test_a_closed_tournament_is_not_activated_into(got):
    r = _ok(got["5T"])
    assert r["final"]["status"] == "pending", r
    assert r["final"]["series_id"] is None, r
    assert r["final"]["pair_series"] == 0, r


def test_a_key_share_holder_does_not_stop_the_activation(got):
    r = _ok(got["2K"])
    assert r["outcome"] == "ran", r
    assert r["final"]["status"] == "ready", r
    assert r["final"]["series_id"] is not None, r
    assert r["final"]["pair_series"] == 1, r


def test_the_feeder_reread_comes_after_the_lock(got):
    r = _ok(got["3A"])
    assert r["final"]["status"] == "ready", r
    assert r["final"]["p2"] == r["new_winner"], r
    assert r["final"]["series_p2"] == r["new_player"], r


def test_a_feeder_opened_again_stops_the_visit_at_the_second_gate(got):
    r = _ok(got["3R"])
    assert r["final"]["status"] == "pending", r
    assert r["final"]["series_id"] is None, r
    assert r["final"]["pair_series"] == 0, r


@pytest.mark.parametrize("kind", ["sync", "async"])
def test_the_opening_and_its_deadline_count_from_behind_the_wait_for_the_pair(got, kind):
    r = _ok(got["4W"])[kind]
    assert r["outcome"] == "waited", r
    assert r["status"] == "ready", r
    assert r["started_at"] >= r["let_go"], r
    assert r["due"] - r["started_at"] == r["length"], r


def test_the_match_shape_is_taken_again_under_the_lock(got):
    r = _ok(got["3Q"])
    assert r["final"]["status"] == "ready", r
    assert r["final"]["p2"] == r["new_seat"], r
    assert r["final"]["series_p2"] == r["new_player"], r
