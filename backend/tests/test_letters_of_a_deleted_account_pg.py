"""LETTER-GONE-1: the bot's letters and an account that is deleted, on
PostgreSQL, through inv_pg (the real deletion, the real writers).

A letter is a pending_dms row without a relay_code. It holds the addressee's
raw Steam id and the text, and until this change nothing ever deleted one:
the deletion took relay rows only.

1. The deletion takes every row addressed to the account, delivered or
   waiting, and its locking pass covers every row its two DELETEs take.
2. Every writer reads the players row under FOR KEY SHARE and with deleted_at
   in the condition. So whichever of a letter and the deletion is first, no
   letter is left: the deletion waits for a letter that is on its way, and a
   letter waits for a deletion that is on its way and then queues nothing.
3. A writer of several letters in one statement (the tournament's two) skips a
   players row that is held, and waits for nobody.
4. The clean-up takes the letters of accounts deleted before: found by their
   players row or on the deletion's ledger, bounded, never waiting.
5. A new writer of the table is held to the same (the source is read).
"""
import ast
import asyncio
import glob
import inspect
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.normpath(os.path.join(HERE, "..", "api"))
sys.path.insert(0, API)
sys.path.insert(0, HERE)

from inv_pg import case  # noqa: E402

import database  # noqa: E402
import main  # noqa: E402
import models  # noqa: E402
import tournaments  # noqa: E402
from test_mail_case_scrub_pg import (  # noqa: E402
    BOUND, _arm, _delete, _finish, _ledger, _name, _parked, _parks, _relay_row, _settle)
from test_mdpl_deletion_lock_order_pg import RELAY_PASS_MARK, _order_only, _sent  # noqa: E402

INSERT = "INSERT INTO pending_dms (steam_id, content)"
STATES = {                                      # a letter's state: its columns
    "waiting": "NULL, FALSE, NULL",
    "delivered": "NOW(), FALSE, NULL",
    "undeliverable": "NOW(), TRUE, NULL",
    "cancelled": "NULL, FALSE, NOW()",
}


async def letter(env, sid, content, state="waiting"):
    return await env.conn.fetchval(
        "INSERT INTO pending_dms (steam_id, content, delivered_at, undeliverable, cancelled_at)"
        " VALUES ($1, $2, %s) RETURNING id" % STATES[state], sid, content)


async def left(env, *sids):
    """The texts still queued for these ids, every state."""
    return sorted(r["content"] for r in await env.conn.fetch(
        "SELECT content FROM pending_dms WHERE steam_id = ANY($1::text[])", list(sids)))


async def deleted(env, p):
    got = await env.conn.fetchrow("SELECT steam_id, deleted_at FROM players WHERE id = $1", p.id)
    return got["deleted_at"] is not None and got["steam_id"] != p.sid


# -- the writers ------------------------------------------------------------------

async def _artwork(env, p):
    """The artist's submission waits for its review: the review that refuses it, as fn(db)."""
    await env.conn.execute(
        "INSERT INTO artist_users (steam_id, display_name, granted_by_steam_id)"
        " VALUES ($1, 'artist', $1) ON CONFLICT (steam_id) DO NOTHING", p.sid)
    sub = await env.conn.fetchval(
        "INSERT INTO cosmetic_submissions (artist_steam_id, name, slot, png_data, png_bytes)"
        " VALUES ($1, 'Lantern', 'eyes', '\\x00'::bytea, 1) RETURNING id", p.sid)
    mod = await env.player()

    async def review(db):
        return await main._admin_cosmetic_review_impl(
            db, mod.sid, sub, "deny", 1, render_scale=None, note="Too small.", review_target="t",
            scale_centi=100, offset_x_milli=0, offset_y_milli=0)

    async def done():
        return await env.conn.fetchval("SELECT status FROM cosmetic_submissions WHERE id = $1", sub) == "denied"
    return review, done


async def _called_up(env, p):
    """A place in a locked tournament became free: the message to the player who moves up, as fn(db)."""
    now = datetime.now(timezone.utc).replace(microsecond=0)
    async with env.sm() as s:
        t = models.Tournament(kind="sync", status="locked", default_start_ts=now + timedelta(hours=4), lock_at=now,
                              voting_closes_at=now, locked_at=now, min_players=8, max_players=16)
        s.add(t)
        await s.commit()
        tid = t.id

    async def promote(db):
        t = await tournaments._get_tournament(db, tid)
        await tournaments._tell_called_up(db, t, p.id)
        t.max_players = 32                                    # stands for the promotion: it goes through or not
        await db.commit()
        return {"status": "promoted"}

    async def done():
        return await env.conn.fetchval("SELECT max_players FROM tournaments WHERE id = $1", tid) == 32
    return promote, done


WRITERS = {"artwork": _artwork, "called_up": _called_up}
each_writer = pytest.mark.parametrize("writer", sorted(WRITERS))


# -- 1. what the deletion takes ---------------------------------------------------

def test_the_deletion_takes_every_letter_to_the_account_and_no_other(monkeypatch):
    async def body(env):
        _arm(env)
        p, q = await env.players(2)
        for state in STATES:
            await letter(env, p.sid, "to p, " + state, state)
        await letter(env, q.sid, "to q")
        await _relay_row(env, p, q, await _sent(env, q, p))
        await _relay_row(env, q, p, await _sent(env, p, q))
        assert len(await left(env, p.sid)) >= 5, await left(env, p.sid)
        a = await _delete(env, p)
        assert a.status == 200 and a["status"] == "anonymized", a
        assert await deleted(env, p)
        assert await left(env, p.sid) == [], "a letter to the deleted account is left"
        assert await left(env, q.sid) == ["to q"], "a letter to another account went, or p's own mail stayed"
        assert await env.conn.fetchval(
            "SELECT count(*) FROM pending_dms WHERE steam_id = $1 OR sender_steam_id = $1", p.sid) == 0
    case(monkeypatch, body, prefix="mdpl")


def test_the_locking_pass_covers_every_row_the_two_deletes_take(monkeypatch):
    """One lock order on pending_dms: a row that a DELETE takes and the pass
    did not would be waited for out of id order."""
    async def body(env):
        p, q = await env.players(2)
        for state in STATES:
            await letter(env, p.sid, "to p, " + state, state)
        await letter(env, q.sid, "to q")
        await _relay_row(env, p, q, await _sent(env, q, p))
        await _relay_row(env, q, p, await _sent(env, p, q))
        async with env.sm() as db:
            binds = {"sid": p.sid, "pid": p.id}
            held = [r[0] for r in (await db.execute(text(main._ERASE_RELAY_DMS_LOCK_SQL), binds)).fetchall()]
            took = set()
            for sql in (main._ERASE_RELAY_DMS_TO_SQL, main._ERASE_RELAY_DMS_FROM_SQL):
                took |= {r[0] for r in (await db.execute(text(sql + " RETURNING id"), {
                    k: v for k, v in binds.items() if ":" + k in sql})).fetchall()}
            await db.rollback()
        assert held == sorted(held) and set(held) == took and len(took) >= 6, (held, sorted(took))
    case(monkeypatch, body, prefix="mdpl")


# -- 2. each writer, and the deletion ---------------------------------------------

async def _let_go(tasks, spot):
    """Whatever became of the case: nobody stays parked, and the tasks it started end (or BOUND passes)
    before the case is cleaned up. So a red is the assertion's own sentence, not a clean-up that waits."""
    spot.release.set()
    if tasks:
        await asyncio.wait(tasks, timeout=BOUND)


@each_writer
def test_control_a_living_account_gets_its_letter(monkeypatch, writer):
    async def body(env):
        p = await env.player()
        write, done = await WRITERS[writer](env, p)
        a = await env.call(write)
        assert a.status == 200 and await done(), a
        assert len(await left(env, p.sid)) == 1, await left(env, p.sid)
    case(monkeypatch, body, prefix="mdpl")


@each_writer
def test_behind_the_deletion_no_letter_is_queued(monkeypatch, writer):
    """The artwork keeps the artist's raw id, so its review comes to the
    writer with the id of a deleted account; the review itself goes through."""
    async def body(env):
        _arm(env)
        p = await env.player()
        write, done = await WRITERS[writer](env, p)
        assert (await _delete(env, p)).status == 200
        a = await env.call(write)
        assert a.status == 200 and await done(), a
        assert await env.conn.fetchval("SELECT count(*) FROM pending_dms") == 0
    case(monkeypatch, body, prefix="mdpl")


def test_an_id_seen_again_behind_its_deletion_gets_no_letter(monkeypatch):
    """A purged id that comes back has a players row with the raw id and deleted_at."""
    async def body(env):
        _arm(env)
        p = await env.player()
        write, done = await _artwork(env, p)
        await env.conn.execute("UPDATE players SET deleted_at = NOW() WHERE id = $1", p.id)
        a = await env.call(write)
        assert a.status == 200 and await done(), a
        assert await left(env, p.sid) == []
    case(monkeypatch, body, prefix="mdpl")


@each_writer
def test_the_deletion_waits_for_a_letter_on_its_way_and_takes_it(monkeypatch, writer):
    async def body(env):
        _arm(env)
        _order_only(env)
        p = await env.player()
        write, done = await WRITERS[writer](env, p)
        spot, tasks = _parks(env)(INSERT, "after"), []
        try:
            tasks.append(asyncio.create_task(env.call(write)))
            await _parked(spot, tasks[0])                      # the letter is written and not committed
            tasks.append(asyncio.create_task(_delete(env, p)))
            state, w = await _settle(env, tasks[1], by=spot.pid)
            assert state == "waits", ("the deletion went past a letter on its way", state, w)
            a, d = await _finish(tasks, [spot])
        finally:
            await _let_go(tasks, spot)
        assert a.status == 200 and d.status == 200 and d["status"] == "anonymized", (_name(a), _name(d))
        assert await done() and await deleted(env, p)
        assert await left(env, p.sid) == [], "the letter outlived the account"
    case(monkeypatch, body, prefix="mdpl")


@each_writer
def test_a_letter_waits_for_the_deletion_on_its_way_and_queues_nothing(monkeypatch, writer):
    async def body(env):
        _arm(env)
        _order_only(env)
        p = await env.player()
        write, done = await WRITERS[writer](env, p)
        spot, tasks = _parks(env)(RELAY_PASS_MARK, "before"), []
        try:
            tasks.append(asyncio.create_task(_delete(env, p)))
            await _parked(spot, tasks[0])                      # behind the anonymising UPDATE, before the pass
            tasks.append(asyncio.create_task(env.call(write)))
            state, w = await _settle(env, tasks[1], by=spot.pid)
            assert state == "waits", ("the letter did not ask the held players row", state, w)
            d, a = await _finish(tasks, [spot])
        finally:
            await _let_go(tasks, spot)
        assert a.status == 200 and d.status == 200 and d["status"] == "anonymized", (_name(a), _name(d))
        assert await done() and await deleted(env, p)
        assert await env.conn.fetchval("SELECT count(*) FROM pending_dms") == 0, "a letter to a deleted account"
    case(monkeypatch, body, prefix="mdpl")


# -- 3. the tournament's letters --------------------------------------------------

async def _due(env, voters, others):
    """A sync tournament in voting: `voters` agree on its one slot, `others`
    signed up without a vote for it. Returns its id."""
    now = datetime.now(timezone.utc).replace(microsecond=0)
    lock_at = now + timedelta(hours=48)
    slot = lock_at + timedelta(hours=48)
    async with env.sm() as s:
        t = models.Tournament(kind="sync", status="voting", default_start_ts=slot, lock_at=lock_at,
                              voting_closes_at=lock_at, min_players=8, max_players=16)
        s.add(t)
        await s.flush()
        tid = t.id
        for who in (*voters, *others):
            s.add(models.TournamentSignup(tournament_id=tid, player_id=who.id, is_speculative=False))
        await s.flush()
        for who in voters:
            s.add(models.TournamentTimeVote(tournament_id=tid, player_id=who.id, slot_ts=slot))
        await s.commit()
    return tid


async def _lock(env, tid):
    async with env.sm() as db:
        performed = await tournaments.lock_tournament(db, await db.get(models.Tournament, tid))
        await db.commit()
    return performed


def test_the_lock_writes_to_the_players_it_takes_out_but_to_no_deleted_one(monkeypatch):
    async def body(env):
        voters, (told, gone) = await env.players(8), await env.players(2)
        tid = await _due(env, voters, (told, gone))
        await env.conn.execute("UPDATE players SET deleted_at = NOW() WHERE id = $1", gone.id)
        assert await _lock(env, tid) is True
        got = await left(env, told.sid)
        assert len(got) == 1 and got[0].startswith("The %s tournament locked for " % tournaments._kind_label("sync")), got
        assert await env.conn.fetchval("SELECT count(*) FROM pending_dms") == 1, "a letter to somebody else"
    case(monkeypatch, body, prefix="mdpl")


def test_the_lock_waits_for_no_players_row(monkeypatch):
    """One of the players it takes out is held as a deletion or a change of a
    Discord link holds the row: the lock goes through, the others are told."""
    async def body(env):
        voters, (a, held, b) = await env.players(8), await env.players(3)
        tid = await _due(env, voters, (a, held, b))
        side = await env.side()
        await side.execute("BEGIN")
        await side.execute("SELECT 1 FROM players WHERE id = $1 FOR UPDATE", held.id)
        try:
            assert await asyncio.wait_for(_lock(env, tid), 10) is True
        finally:
            await side.execute("ROLLBACK")
        assert [len(await left(env, p.sid)) for p in (a, held, b)] == [1, 0, 1]
    case(monkeypatch, body, prefix="mdpl")


@pytest.mark.parametrize("state", ["held", "deleted"])
def test_the_waiting_lists_letters_ask_the_players_row_and_wait_for_nobody(monkeypatch, state):
    """The lock tells who waits; a player whose row is held, or whose account is deleted, gets neither the
    letter nor the notice that stands for it, and the others are told."""
    async def body(env):
        inside, (a, p, b) = await env.players(8), await env.players(3)
        tid = await _due(env, inside, ())
        await env.conn.execute("UPDATE tournaments SET min_players = 8, max_players = 8 WHERE id = $1", tid)
        await env.conn.executemany("INSERT INTO tournament_signups (tournament_id, player_id, is_speculative)"
                                   " VALUES ($1, $2, TRUE)", [(tid, x.id) for x in (a, p, b)])
        side = await env.side()
        await side.execute("BEGIN")
        if state == "held":
            await side.execute("SELECT 1 FROM players WHERE id = $1 FOR UPDATE", p.id)
        else:
            await env.conn.execute("UPDATE players SET deleted_at = NOW() WHERE id = $1", p.id)
        try:
            async with env.sm() as db:
                assert await asyncio.wait_for(tournaments.lock_tournament(
                    db, await db.get(models.Tournament, tid), force=True), 20) is True
                await db.commit()
        finally:
            await side.execute("ROLLBACK")
        assert [len(await left(env, x.sid)) for x in (a, p, b)] == [1, 0, 1]
        told = await env.conn.fetch("SELECT player_id FROM tournament_notices WHERE tournament_id = $1"
                                    " AND notice_type = 'waiting_list'", tid)
        assert {r["player_id"] for r in told} == {a.id, b.id}
    case(monkeypatch, body, prefix="mdpl")


# -- 4. the clean-up --------------------------------------------------------------

async def _scrub(env):
    async with env.sm() as db:
        res = await main._letter_scrub_pass(db)
        await db.commit()
    return res


async def _old_letters(env):
    """The four ids of the queue: `again` has a players row that says deleted,
    `ledger` stands on the deletion's ledger alone, `never` is known to
    nobody, `lives` has a living account; two letters each."""
    lives, again = await env.players(2)
    await env.conn.execute("UPDATE players SET deleted_at = NOW() WHERE id = $1", again.id)
    ids = {"lives": lives.sid, "again": again.sid, "ledger": "76561190040699911", "never": "76561190040699912"}
    await _ledger(env, ids["ledger"])
    for name, sid in ids.items():
        await letter(env, sid, name + " waiting")
        await letter(env, sid, name + " delivered", "delivered")
    return ids


def test_the_clean_up_takes_the_letters_of_deleted_accounts_and_no_other(monkeypatch):
    async def body(env):
        _arm(env)
        ids = await _old_letters(env)
        assert await _scrub(env) == {"armed": True, "ids": 3, "gone": 2, "rows": 4}
        assert await left(env, *ids.values()) == ["lives delivered", "lives waiting", "never delivered", "never waiting"]
        assert await _scrub(env) == {"armed": True, "ids": 1, "gone": 0, "rows": 0}
    case(monkeypatch, body, prefix="mdpl")


def test_the_clean_up_without_the_secret_asks_no_ledger_and_says_so(monkeypatch, capsys):
    async def body(env):
        _arm(env)
        ids = await _old_letters(env)
        env.mp.setattr(main, "MATCH_HMAC_SECRET", "")
        env.mp.setattr(database, "async_session", env.sm)
        env.mp.setitem(main._LETTER_SCRUB_STATE, "next", 0.0)
        capsys.readouterr()
        await main._letter_scrub_arm()
        lines = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("[LETTER-SCRUB]")]
        assert len(lines) == 1 and "the deletion ledger was not asked" in lines[0] and "2 row(s) deleted" in lines[0], lines
        assert not [sid for sid in ids.values() if sid in lines[0]], lines
        assert len(await left(env, ids["ledger"])) == 2 and await left(env, ids["again"]) == []
    case(monkeypatch, body, prefix="mdpl")


def test_the_clean_up_waits_for_no_row_and_takes_it_the_next_time(monkeypatch):
    async def body(env):
        _arm(env)
        ids = await _old_letters(env)
        side = await env.side()
        await side.execute("BEGIN")
        await side.execute("SELECT 1 FROM pending_dms WHERE content = 'ledger waiting' FOR UPDATE")
        try:
            res = await asyncio.wait_for(_scrub(env), 10)
        finally:
            await side.execute("ROLLBACK")
        assert res["rows"] == 3 and await left(env, ids["ledger"], ids["again"]) == ["ledger waiting"], res
        assert (await _scrub(env))["rows"] == 1 and await left(env, ids["ledger"]) == []
    case(monkeypatch, body, prefix="mdpl")


def test_the_arm_runs_once_an_hour_and_again_at_once_behind_a_full_pass(monkeypatch, capsys):
    async def body(env):
        _arm(env)
        ids = await _old_letters(env)
        env.mp.setattr(database, "async_session", env.sm)
        env.mp.setattr(main, "_LETTER_SCRUB_ROWS", 3)
        env.mp.setitem(main._LETTER_SCRUB_STATE, "next", 0.0)
        capsys.readouterr()
        seen = []
        for _ in range(3):
            await main._letter_scrub_arm()
            seen.append(len(await left(env, ids["ledger"], ids["again"])))
        lines = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("[LETTER-SCRUB]")]
        assert seen == [1, 0, 0] and len(lines) == 2, (seen, lines)       # full, the rest, not due
        assert "3 row(s) deleted" in lines[0] and "1 row(s) deleted" in lines[1], lines
    case(monkeypatch, body, prefix="mdpl")


def test_a_clean_up_that_fails_does_not_reach_the_loop(monkeypatch, capsys):
    async def body(env):
        env.mp.setattr(database, "async_session", env.sm)
        env.mp.setattr(main, "_LETTER_SCRUB_IDS_SQL", "SELECT 1 / 0")
        env.mp.setitem(main._LETTER_SCRUB_STATE, "next", 0.0)
        capsys.readouterr()
        await main._letter_scrub_arm()
        out = capsys.readouterr().out
        assert "[LETTER-SCRUB] sweep error: " in out, out[-500:]
    case(monkeypatch, body, prefix="mdpl")


# -- 5. read in the source --------------------------------------------------------

def _said(node):
    """The text of a string, or of strings and calls that are joined by +; None for anything else."""
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        sides = _said(node.left), _said(node.right)
        return None if sides == (None, None) else " <call> ".join(x or "" for x in sides)
    return None


def _writers_of_the_table():
    """(file, statement) of every statement of the api that inserts into pending_dms, the joined ones whole."""
    out = []
    for path in sorted(glob.glob(os.path.join(API, "*.py"))):
        with open(path, encoding="utf-8") as fh:
            src = fh.read()
        if "INSERT INTO pending_dms" not in src:
            continue
        tree = ast.parse(src)
        inner = {id(x) for n in ast.walk(tree) if isinstance(n, ast.BinOp) for x in (n.left, n.right)}
        out += [(os.path.basename(path), " ".join(said.split())) for n in ast.walk(tree)
                if id(n) not in inner and re.search(r"INSERT INTO pending_dms\b", said := _said(n) or "")]
    return out


def test_every_writer_of_the_table_asks_the_players_row_under_its_lock():
    found = _writers_of_the_table()
    # A mail's copy: its two fan-outs hold the recipients' players rows already (test_mail.py pins the text).
    letters = [(f, s) for f, s in found if "relay_code" not in s.split("INSERT INTO pending_dms")[1].split(")")[0]]
    assert sorted(f for f, _ in letters) == ["main.py"] + ["tournaments.py"] * 3, json.dumps(found, indent=1)
    for name, sql in letters:
        assert re.search(r"(FROM|JOIN) players p\b", sql), (name, sql)
        assert "p.deleted_at IS NULL" in sql and "FOR KEY SHARE OF p" in sql, (name, sql)
    assert len(found) - len(letters) == 1, json.dumps(found, indent=1)


def test_the_loop_runs_the_clean_up_and_the_two_other_writers_share_one_statement():
    assert inspect.getsource(main.queue_cleanup_loop).count("await _letter_scrub_arm()") == 1
    for fn in (main.min_version_autoraise_loop, main._queue_cosmetic_review_dm):
        assert inspect.getsource(fn).count("_LETTER_SQL") == 1, fn.__name__
