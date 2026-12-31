"""MISS-RATE-LAG: a no-show counts in the miss rate that is stored with it.

`_recompute_player_penalty` (tournaments.py) counts a player's signups of the
last 90 days and those of them marked `forfeited`, and stores the share in
player_tournament_penalty; the tournament page shows it as "Your no-show
penalty". The overdue sweep sets `forfeited` on the signup OBJECT and calls it
at once. Its count is a text statement, and a session sends its pending changes
by itself before an ORM statement only, not before a text one (SQLAlchemy 2.0,
Session._execute_internal), so the count read the table as it stood before the
no-show: the stored rate was one miss behind until the next recompute.

On PostgreSQL (a case schema of inv_pg, CF_TEST_PG_DSN; the data invented).
Every seat has one earlier signup of ten days ago, so a stored rate of one miss
in two signups differs from both "nothing counted" and "everything missed":
  - the five ways the sweep marks a seat, each driven through
    _resolve_overdue_match (both absent marks two seats); a banned seat is marked
    and stores no rate, because a ban is no no-show (TOURNAMENT-SETTLE part 3);
  - a player with an earlier miss: two of two;
  - controls: two seats that are present are asked who goes on (the deadline is an
    hour old and no game began), and are not marked and get no row; the
    count itself, asked with nothing pending, answers the same numbers;
  - the mutant (the flush taken out) stores the rate without the no-show.
"""
import inspect
import os
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.normpath(os.path.join(HERE, "..", "api"))
for _p in (API, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pytest  # noqa: E402
from sqlalchemy import select  # noqa: E402

import database  # noqa: E402
import main  # noqa: E402,F401  (inv_pg's Env patches main's seams)
import test_ban_record_tournament_rows_pg as TR  # noqa: E402
import tournaments  # noqa: E402
from models import TournamentMatch  # noqa: E402

# Ten days weigh 1 - 10/90 against 1 for a signup of now (the docstring's
# linear decay), so one miss now in two signups is 1 / (1 + 8/9) = 9/17.
ONE_NEW_MISS_OF_TWO = 0.529412

# name -> (the word the ban read answers for seat p, the seats with a fresh
# heartbeat, the check-in answer of a seat, the seats marked, the match's end)
CELLS = {
    "one seat banned": ("banned", "", {}, "p", "forfeit"),
    "second seat absent": ("", "p", {}, "q", "forfeit"),
    "first seat absent": ("", "q", {}, "p", "forfeit"),
    "one seat silent": ("", "", {"p": "yes_playing"}, "q", "forfeit"),
    "both absent": ("", "", {}, "pq", "double_forfeit"),
}


async def _signup(env, tid, p, *, days=0, ready=False, forfeited=False):
    sid = uuid.uuid4()
    await env.conn.execute(
        "INSERT INTO tournament_signups (id, tournament_id, player_id, is_speculative,"
        " signed_up_at, ready_at, forfeited)"
        " VALUES ($1, $2, $3, FALSE, NOW() - make_interval(days => $4),"
        " CASE WHEN $5 THEN NOW() END, $6)", sid, tid, p.id, days, ready, forfeited)
    return sid


async def _earlier(env, p, forfeited=False):
    """One signup of ten days ago in a tournament that is over."""
    tid = await TR._tournament(env, "completed")
    await _signup(env, tid, p, days=10, forfeited=forfeited)


async def _stored(env, p):
    """(missed, signups, rate) as committed; None without a row."""
    r = await env.conn.fetchrow(
        "SELECT missed_90d, signups_90d, cached_penalty_pct FROM player_tournament_penalty"
        " WHERE player_id = $1", p.id)
    return None if r is None else (r["missed_90d"], r["signups_90d"], round(r["cached_penalty_pct"], 6))


async def _sweep(env, word="", ready="", answers=None, kind="async", missed_before=False):
    """One overdue match resolved and committed; the match's status, the marks
    and the stored rates of both seats."""
    p, q = await env.player(), await env.player()
    for who in (p, q):
        await _earlier(env, who, forfeited=missed_before)
    tid = await TR._tournament(env, "running", kind)
    s1 = await _signup(env, tid, p, ready="p" in ready)
    s2 = await _signup(env, tid, q, ready="q" in ready)
    mid = await TR._match(env, tid, s1, s2, "ready")
    for seat, answer in (answers or {}).items():
        await env.conn.execute(
            "INSERT INTO tournament_match_checkins (id, match_id, player_id, answer, answered_at)"
            " VALUES ($1, $2, $3, $4, NOW())", uuid.uuid4(), mid, {"p": p, "q": q}[seat].id, answer)

    async def go(db):
        m = (await db.execute(select(TournamentMatch).where(TournamentMatch.id == mid)
                              .with_for_update())).scalar_one()
        await tournaments._resolve_overdue_match(db, m)
    with TR._spy({str(p.id): word}):
        got, _ = await TR._call(env, go)
    state = await TR._match_state(env, mid, {"p": s1, "q": s2})
    return {"answer": got[0], "status": state["status"], "marked": state["forfeited"],
            "stored": {"p": await _stored(env, p), "q": await _stored(env, q)}}


async def _quiet_count(env):
    """The count asked by itself, one of two signups missed and committed."""
    p = await env.player()
    await _earlier(env, p)
    tid = await TR._tournament(env, "running")
    await _signup(env, tid, p, forfeited=True)
    got, _ = await TR._call(env, lambda db: tournaments._recompute_player_penalty(db, p.id))
    return {"answer": got[0], "rate": got[1], "stored": await _stored(env, p)}


FLUSH = "    await db.flush()\n"


def _without_the_flush():
    """The mutant: _recompute_player_penalty with its one flush taken out."""
    src = inspect.getsource(tournaments._recompute_player_penalty)
    if src.count(FLUSH) != 1:
        return None
    ns = dict(vars(tournaments))
    exec(compile(src.replace(FLUSH, ""), "<mutant>", "exec"), ns)
    return ns["_recompute_player_penalty"]


@pytest.fixture(scope="module")
def got():
    from inv_pg import case
    out = {"cells": {}}

    async def body(env):
        out["autoflush"] = (database.async_session.kw.get("autoflush", True),
                            env.sm.kw.get("autoflush", True))
        for name, (word, ready, answers, _marked, _end) in CELLS.items():
            out["cells"][name] = await TR._guard(_sweep(env, word, ready, answers))
        out["again"] = await TR._guard(_sweep(env, ready="p", missed_before=True))
        out["present"] = await TR._guard(_sweep(env, ready="pq", kind="sync"))
        out["quiet"] = await TR._guard(_quiet_count(env))
        mutant = _without_the_flush()
        out["mutant"] = "no flush in the function"
        if mutant is not None:
            with pytest.MonkeyPatch.context() as mp:
                mp.setattr(tournaments, "_recompute_player_penalty", mutant)
                out["mutant"] = await TR._guard(_sweep(env))

    with pytest.MonkeyPatch.context() as mp:
        case(mp, body, prefix="mrl")
    for k, v in list(out["cells"].items()) + [(k, out[k]) for k in ("again", "present", "quiet", "mutant")]:
        print("[MRL] %s: %r" % (k, v))
    return out


def test_the_case_sessions_flush_as_the_products_do(got):
    """The harness's session maker and the product's have the same autoflush,
    so a lag seen here is one the product has."""
    assert got["autoflush"] == (True, True), got["autoflush"]


@pytest.mark.parametrize("cell", CELLS)
def test_a_no_show_counts_in_the_rate_stored_with_it(got, cell):
    r, (word, _ready, _answers, marked, end) = got["cells"][cell], CELLS[cell]
    assert "error" not in r and r["answer"] == "ok" and r["status"] == end, r
    assert r["marked"] == {"p": "p" in marked, "q": "q" in marked}, r
    for seat in "pq":
        want = (1, 2, pytest.approx(ONE_NEW_MISS_OF_TWO, abs=1e-4)) if seat in marked and not word else None
        assert r["stored"][seat] == want, (seat, r)


def test_a_second_no_show_counts_beside_the_first(got):
    r = got["again"]
    assert "error" not in r and r["marked"] == {"p": False, "q": True}, r
    assert r["stored"] == {"p": None, "q": (2, 2, 1.0)}, r


def test_control_two_present_seats_are_not_marked(got):
    r = got["present"]
    assert "error" not in r and r["answer"] == "ok" and r["status"] == "noshow_ask", r
    assert r["marked"] == {"p": False, "q": False} and r["stored"] == {"p": None, "q": None}, r


def test_control_the_count_with_nothing_pending(got):
    r = got["quiet"]
    assert "error" not in r and r["answer"] == "ok", r
    assert r["rate"] == pytest.approx(ONE_NEW_MISS_OF_TWO, abs=1e-4), r
    assert r["stored"] == (1, 2, pytest.approx(ONE_NEW_MISS_OF_TWO, abs=1e-4)), r


def test_mutant_without_the_flush_the_rate_is_one_miss_behind(got):
    r = got["mutant"]
    assert isinstance(r, dict) and "error" not in r and r["status"] == "double_forfeit", r
    assert r["marked"] == {"p": True, "q": True}, r
    assert r["stored"] == {"p": (0, 2, 0.0), "q": (0, 2, 0.0)}, r
