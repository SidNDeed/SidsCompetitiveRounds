"""What the shop and artist suites on PostgreSQL share (SHOP-AND-ARTIST).

Over inv_pg's case schema and through the real handlers: the seeds, the calls
with their signatures, the overlap of two callers, and the mutants. The two
session checks are stood in for (inv_pg's soft one, and here the strict one);
everything a purchase, a gift or an upload does to the database runs as written.

THE OVERLAP. `overlap` parks the first caller directly after a statement it
names, holding every lock it has taken, and only then starts the second. The
second must end or wait for the first before the first goes on, so the two
really stand in the same moment; the answer says which of the two it did.

A MUTANT changes one statement on its way to the server (env.rewriting) or
one place in a function's source (`remade`), runs a scene and expects the tag
the scene asserts first. A scene that would pass without the rule is named so.
All ids are invented.
"""

import asyncio
import hashlib
import hmac
import inspect
import os
import re
import sys
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

from inv_pg import FLOOR, Req, case, waiting_on  # noqa: E402

import main  # noqa: E402
from test_mail_case_scrub_pg import BOUND, _arm, _name, _parked, _parks, _settle, _waiters  # noqa: E402

GOLD = 1000
# Statements as main.py hands them to AsyncSession.execute: where a caller parks.
COUNTED = "SELECT count(*) AS count_1"                                # the copies sold, read before the cap
DEBITED = "UPDATE players SET gold_spent = COALESCE(gold_spent, 0) + :amt"


def sig(canonical):
    return hmac.new(main.MATCH_HMAC_SECRET.encode(), canonical.encode(), hashlib.sha256).hexdigest()


async def _yes(*_a, **_k):
    return True


def scene(monkeypatch, body, prefix="shop"):
    """`body(env)` in a case of its own, armed."""
    async def go(env):
        _arm(env)
        env.mp.setattr(main, "_strict_steam_session_ok", _yes)
        top = await env.conn.fetchval("SELECT COALESCE(max(id), 0) FROM shop_items")
        try:
            await asyncio.wait_for(body(env), 6 * BOUND)
        finally:
            # shop_items holds seed rows of the build: the case pool keeps the build for the next
            # case only when the table is as it was (the copies go with their items)
            await env.conn.execute("SET lock_timeout = '10s'")
            await env.conn.execute("DELETE FROM shop_items WHERE id > $1", top)
    case(monkeypatch, go, prefix=prefix)


def red(monkeypatch, body, tag, prefix="shop"):
    """The scene fails, and first at the assertion that carries `tag`."""
    with pytest.raises(AssertionError) as got:
        scene(monkeypatch, body, prefix=prefix)
    assert "(" + repr(tag) in str(got.value)[:400], ("another assertion", str(got.value)[:600])


def remade(name, *edits):
    """main.<name> from its source, each (old, new) made in the one place it
    stands. It reads main's namespace as the original does; the decorator,
    which would register a route, is left out."""
    src = inspect.getsource(getattr(main, name))
    src = src[re.search(r"^(async )?def ", src, re.M).start():]
    for old, new in edits:
        assert src.count(old) == 1, ("the mutant's place", name, src.count(old), old)
        src = src.replace(old, new)
    local = {}
    exec(compile(src, "<%s, changed>" % name, "exec"), main.__dict__, local)
    return local[name]


# -- seeds --------------------------------------------------------------------------------

async def rich(env, n, gold=GOLD):
    """n players with `gold` each."""
    ps = await env.players(n)
    await env.conn.execute("UPDATE players SET gold_earned = $2, gold_spent = 0 WHERE id = ANY($1::uuid[])",
                           [p.id for p in ps], gold)
    return ps


async def artist(env, gold=0):
    (a,) = await rich(env, 1, gold)
    await env.conn.execute("INSERT INTO artist_users (steam_id, display_name) VALUES ($1, $2)", a.sid, a.name)
    return a


async def item(env, sku, *, by=None, cap=None, price=100, kind="title", ready=True, floor=None):
    """One shop item; its id. A new face is born shut (148's trigger), so what is asked for is
    written again after the insert."""
    iid = await env.conn.fetchval(
        "INSERT INTO shop_items (sku, kind, name, description, price, rarity, catalog_ready, stock_limit,"
        " artist_steam_id, min_client_version, released_at)"
        " VALUES ($1, $2, $1, 'd', $3, 'common', $4, $5, $6, $7, now()) RETURNING id",
        sku, kind, price, ready, cap, by.sid if by is not None else None, floor)
    await env.conn.execute("UPDATE shop_items SET catalog_ready = $2, stock_limit = $3 WHERE id = $1",
                           iid, ready, cap)
    return iid


async def give(env, p, iid, conn=None):
    """A copy that some other grant of the server writes."""
    await (conn or env.conn).execute(
        "INSERT INTO player_items (player_id, item_id, purchased_at, purchase_price, royalty_resolved)"
        " VALUES ($1, $2, now(), 0, TRUE)", p.id, iid)


# -- calls --------------------------------------------------------------------------------

def buy(p, sku, **kw):
    return lambda db: main.purchase_item(request=Req(p.sid), steam_id=p.sid, sku=sku,
                                         sig=sig("buy:%s:%s" % (p.sid, sku)),
                                         expected_price=kw.get("expected_price"), db=db)


def gift(a, p, sku):
    return lambda db: main.artist_gift(request=Req(a.sid), steam_id=a.sid, sku=sku, target_steam_id=p.sid,
                                       sig=sig("artist:%s:gift:%s:%s" % (a.sid, sku, p.sid)), db=db)


def said(x):
    """What a caller was told: (status code, the status word or the refusal)."""
    if isinstance(x, BaseException):
        return ("crash", _name(x)[:160])
    return (x.status, x.body.get("status") if x.status == 200 else x.body)


# -- two callers --------------------------------------------------------------------------

async def overlap(env, first, second, mark):
    """`first` parks after the statement holding `mark`; `second` then runs until it ends or waits for
    `first`; then both go on. (what first heard, what second heard, "waits" or "done", the answers)."""
    spot = _parks(env)(mark, "after")
    tasks = [asyncio.create_task(env.call(first))]
    try:
        await _parked(spot, tasks[0])
        tasks.append(asyncio.create_task(env.call(second)))
        how, _w = await _settle(env, tasks[1], by=spot.pid)
        spot.release.set()
        a, b = await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), BOUND)
        return said(a), said(b), how, (a, b)
    finally:
        spot.release.set()
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def behind(env, call, sql, *args):
    """A second connection H has run `sql` and not committed. `call` starts and must wait for H; H
    commits; the caller goes on. (what the caller heard, "waits" or "done", the answer)."""
    h = await env.side()
    tr = h.transaction()
    await tr.start()
    task = None
    try:
        await h.execute(sql, *args)
        task = asyncio.create_task(env.call(call))
        how, _w = await _settle(env, task, by=h.get_server_pid())
        await tr.commit()
        tr = None
        (x,) = await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), BOUND)
        return said(x), how, x
    finally:
        if tr is not None:
            await tr.rollback()
        if task is not None:
            await asyncio.gather(task, return_exceptions=True)


# -- what stands afterwards ----------------------------------------------------------------

async def money(env, p):
    """(earned, spent) of a player's row."""
    r = await env.conn.fetchrow("SELECT gold_earned, gold_spent FROM players WHERE id = $1", p.id)
    return r["gold_earned"], r["gold_spent"]


async def ledger(env, p):
    return [(r["amount"], r["reason"]) for r in await env.conn.fetch(
        "SELECT amount, reason FROM gold_transactions WHERE player_id = $1 ORDER BY amount", p.id)]


async def owners(env, iid):
    return {uuid.UUID(str(r["player_id"])) for r in await env.conn.fetch(
        "SELECT player_id FROM player_items WHERE item_id = $1", iid)}


async def audits(env, a):
    return [(r["action"], r["target"]) for r in await env.conn.fetch(
        "SELECT action, target FROM artist_actions WHERE artist_steam_id = $1 ORDER BY id", a.sid)]


__all__ = ["BOUND", "COUNTED", "DEBITED", "FLOOR", "GOLD", "Req", "_parked", "_parks", "_settle", "_waiters",
           "artist", "audits", "behind", "buy", "case", "gift", "give", "item", "ledger", "main", "money",
           "overlap", "owners", "red", "remade", "rich", "said", "scene", "sig", "waiting_on"]
