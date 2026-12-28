"""SHOP-AND-ARTIST 1b: a purchase asked twice answers the same both times.

Five things, each with two sessions in the same moment:
  (a) whoever took the last copy and lost the answer hears "already_owned",
      not "Sold out";
  (b) of two presses at once the second one hears "already_owned": the
      ownership row is written before any gold moves and a second one is no
      error of the database;
  (c) two artists who buy from each other both get their item: the two
      players' rows are taken in id order;
  (d) an account deleted while the purchase waited buys nothing (410 with its
      own words), and one that would be paid is paid nothing;
  (e) the balance answered is the one the debit left.
No gold is lost or paid twice in any of them, before or after.

shop_pg.py says how two callers overlap and what a mutant is.
"""

import asyncio
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from shop_pg import (COUNTED, DEBITED, GOLD, _settle, artist, behind, buy, give, item, ledger, main,  # noqa: E402
                     money, overlap, owners, red, remade, rich, said, scene)

BOUGHT, OWNED = (200, "purchased"), (200, "already_owned")
LOCKED = " ORDER BY id FOR NO KEY UPDATE"
# The deletion's last store on a players row, as far as a sale reads it.
TOMBSTONE = ("UPDATE players SET steam_id = 'deleted_' || left(CAST(id AS text), 8),"
             " display_name = '[Deleted User]', deleted_at = now() WHERE id = $1")


async def _paid_once(env, p, price, heard):
    assert await money(env, p) == (GOLD, price), ("gold once", heard, await money(env, p))
    assert await ledger(env, p) == [(-price, "purchase")], ("ledger once", heard, await ledger(env, p))


# -- (a) ---------------------------------------------------------------------------------------

async def the_lost_answer(env):
    a = await artist(env)
    x, y = await rich(env, 2)
    iid = await item(env, "twice_last_copy", by=a, cap=1)
    first, second, how, _ = await overlap(env, buy(x, "twice_last_copy"), buy(x, "twice_last_copy"), COUNTED)
    assert how == "waits", ("the second press waits", first, second)
    assert (first, second) == (BOUGHT, OWNED), ("the owner of the last copy", first, second)
    again = said(await env.call(buy(x, "twice_last_copy")))
    assert again == OWNED, ("the owner of the last copy", again)
    # the same after the artist shut the sale or barred the buyer: the owner still owns it
    await env.conn.execute("UPDATE shop_items SET stock_limit = -1 WHERE id = $1", iid)
    again = said(await env.call(buy(x, "twice_last_copy")))
    assert again == OWNED, ("the owner of the last copy", again)
    await env.conn.execute("INSERT INTO artist_item_blocks (artist_steam_id, blocked_steam_id) VALUES ($1, $2)",
                           a.sid, x.sid)
    again = said(await env.call(buy(x, "twice_last_copy")))
    assert again == OWNED, ("the owner of the last copy", again)
    await _paid_once(env, x, 100, again)
    # whoever does not own it hears what they heard before
    await env.conn.execute("UPDATE shop_items SET stock_limit = 1 WHERE id = $1", iid)
    assert said(await env.call(buy(y, "twice_last_copy"))) == (409, "Sold out"), "another buyer"
    assert await owners(env, iid) == {x.id}, "one copy"


def test_whoever_took_the_last_copy_hears_already_owned(monkeypatch):
    scene(monkeypatch, the_lost_answer)


ASKED = '''    already = (await db.execute(
        select(PlayerItem).where(PlayerItem.player_id == player.id, PlayerItem.item_id == item.id)
    )).scalar_one_or_none()
    if already is not None:
        return {"status": "already_owned", "sku": sku}

'''
THEN = '''    price = live_price
'''


def test_mutant_the_cap_asked_first(monkeypatch):
    async def body(env):
        env.mp.setattr(main, "purchase_item", remade("purchase_item", (ASKED, ""), (THEN, ASKED + THEN)))
        await the_lost_answer(env)
    red(monkeypatch, body, "the owner of the last copy")


# -- (b) ---------------------------------------------------------------------------------------

async def two_presses(env):
    """An album: its buyers stand on the item's row together, so the two presses meet at the
    buyer's row and at the key of the ownership row, not at the item."""
    env.mp.setattr(main, "_supported_music_skus", lambda request: ["twice_album"])
    (x,) = await rich(env, 1)
    iid = await item(env, "twice_album", kind="music_album", price=600)
    first, second, how, _ = await overlap(env, buy(x, "twice_album"), buy(x, "twice_album"), DEBITED)
    assert how == "waits", ("the second press waits", first, second)
    assert (first, second) == (BOUGHT, OWNED), ("the second press owns it already", first, second)
    assert await owners(env, iid) == {x.id}, "one copy"
    await _paid_once(env, x, 600, (first, second))
    r = await env.conn.fetchrow(
        "SELECT purchase_price, royalty_paid, royalty_rate_pct, royalty_artist_steam_id, royalty_resolved,"
        "       abs(extract(epoch FROM clock_timestamp() - purchased_at)) < 300 AS now"
        "  FROM player_items WHERE player_id = $1 AND item_id = $2", x.id, iid)
    assert tuple(r) == (600, 0, 0, None, True, True), ("the row of the sale", tuple(r))


def test_two_presses_at_once_buy_once(monkeypatch):
    """600 of 1000 gold: the second press would also be refused for its balance, if the balance
    came before the ownership row."""
    scene(monkeypatch, two_presses)


def test_mutant_a_second_ownership_row_is_an_error(monkeypatch):
    async def body(env):
        with env.rewriting("ON CONFLICT (player_id, item_id) DO NOTHING RETURNING item_id", "RETURNING item_id",
                           where="INSERT INTO player_items"):
            await two_presses(env)
    red(monkeypatch, body, "the second press owns it already")


# -- (c) ---------------------------------------------------------------------------------------

async def artists_buy_from_each_other(env):
    a, b = sorted([await artist(env, GOLD), await artist(env, GOLD)], key=lambda p: str(p.id))
    of_a = await item(env, "mutual_a", by=a, price=100)
    of_b = await item(env, "mutual_b", by=b, price=200)
    first, second, how, _ = await overlap(env, buy(b, "mutual_a"), buy(a, "mutual_b"), DEBITED)
    assert how == "waits", ("the second artist waits", first, second)
    assert (first, second) == (BOUGHT, BOUGHT), ("both sales stand", first, second)
    assert (await owners(env, of_a), await owners(env, of_b)) == ({b.id}, {a.id}), "both items"
    assert await money(env, a) == (GOLD + 30, 200), ("a's gold", await money(env, a))
    assert await money(env, b) == (GOLD + 60, 100), ("b's gold", await money(env, b))
    assert await ledger(env, a) == [(-200, "purchase"), (30, "artist_royalty")], "a's ledger"
    assert await ledger(env, b) == [(-100, "purchase"), (60, "artist_royalty")], "b's ledger"


async def the_lower_id_is_taken_first(env):
    """H holds the lower of the two rows. While the sale waits for it, the higher one is free."""
    a, b = sorted([await artist(env, GOLD), await artist(env, GOLD)], key=lambda p: str(p.id))
    for low, high, buyer, by, sku in ((a, b, a, b, "order_low_buys"), (a, b, b, a, "order_high_buys")):
        await item(env, sku, by=by)
        h = await env.side()
        tr = h.transaction()
        await tr.start()
        await h.execute("SELECT 1 FROM players WHERE id = $1 FOR NO KEY UPDATE", low.id)
        task = asyncio.create_task(env.call(buy(buyer, sku)))
        try:
            how, _w = await _settle(env, task, by=h.get_server_pid())
            free = await env.conn.fetchval(
                "SELECT count(*) FROM (SELECT 1 FROM players WHERE id = $1 FOR NO KEY UPDATE SKIP LOCKED) s",
                high.id)
        finally:
            await tr.rollback()
            (x,) = await asyncio.gather(task, return_exceptions=True)
        assert (how, free) == ("waits", 1), ("the lower id first", sku, how, free)
        assert said(x) == BOUGHT, ("the sale after the wait", sku, said(x))


def test_two_artists_buy_from_each_other(monkeypatch):
    async def body(env):
        await artists_buy_from_each_other(env)
        await the_lower_id_is_taken_first(env)
    scene(monkeypatch, body)


def test_mutant_the_two_rows_one_after_the_other(monkeypatch):
    """Without the lock of both rows the buyer's row comes with the debit, the artist's after it."""
    async def body(env):
        with env.rewriting(LOCKED, "", where="FROM players"):
            await artists_buy_from_each_other(env)
    red(monkeypatch, body, "both sales stand")


def test_mutant_the_higher_id_first(monkeypatch):
    async def body(env):
        with env.rewriting(LOCKED, " ORDER BY id DESC FOR NO KEY UPDATE", where="FROM players"):
            await the_lower_id_is_taken_first(env)
    red(monkeypatch, body, "the lower id first")


# -- (d) ---------------------------------------------------------------------------------------

async def deleted_meanwhile(env):
    a = await artist(env)
    x, y = await rich(env, 2)
    iid = await item(env, "gone_buyer", by=a, cap=5)
    heard, how, _ = await behind(env, buy(x, "gone_buyer"), TOMBSTONE, x.id)
    assert how == "waits", ("the sale waits for the deletion", heard)
    assert heard == (410, "Account deleted"), ("the buyer is gone", heard)
    assert await owners(env, iid) == set() and await money(env, x) == (GOLD, 0), "nothing sold to a deleted account"
    assert await ledger(env, x) == [] and await ledger(env, a) == [], "no ledger row"
    heard, how, _ = await behind(env, buy(y, "gone_buyer"), TOMBSTONE, a.id)
    assert (how, heard) == ("waits", BOUGHT), ("the sale stands without its artist", how, heard)
    assert await money(env, a) == (0, 0) and await ledger(env, a) == [], (
        "the artist is gone", await money(env, a), await ledger(env, a))
    r = await env.conn.fetchrow("SELECT royalty_paid, royalty_rate_pct, royalty_artist_steam_id FROM player_items"
                                " WHERE player_id = $1 AND item_id = $2", y.id, iid)
    assert tuple(r) == (0, 30, a.sid), ("the row says what was paid", tuple(r))
    await _paid_once(env, y, 100, heard)


def test_an_account_deleted_meanwhile_neither_buys_nor_earns(monkeypatch):
    scene(monkeypatch, deleted_meanwhile)


def test_mutant_deleted_at_from_the_earlier_read(monkeypatch):
    for old, new, tag in (
            ("    if _gone.get(player.id, True):", "    if player.deleted_at is not None:", "the buyer is gone"),
            ("artist_player is not None and not _gone.get(artist_player.id, True)", "artist_player is not None",
             "the artist is gone")):
        async def body(env, old=old, new=new):
            env.mp.setattr(main, "purchase_item", remade("purchase_item", (old, new)))
            await deleted_meanwhile(env)
        with monkeypatch.context() as mp:
            red(mp, body, tag)


# -- (e) ---------------------------------------------------------------------------------------

async def the_balance_answered(env):
    (x,) = await rich(env, 1)
    await item(env, "balance_title")
    heard, how, ans = await behind(env, buy(x, "balance_title"),
                                   "UPDATE players SET gold_earned = gold_earned + 55, gold_spent = 5 WHERE id = $1",
                                   x.id)
    assert (how, heard) == ("waits", BOUGHT), ("the sale after a payout", how, heard)
    assert ans["new_balance"] == GOLD + 55 - 5 - 100, ("the balance the debit left", ans.body)
    earned, spent = await money(env, x)
    assert ans["new_balance"] == earned - spent, ("the balance the debit left", ans.body)
    # gold that another purchase took meanwhile is not spent a second time
    await item(env, "balance_dear", price=900)
    heard, how, _ = await behind(env, buy(x, "balance_dear"),
                                 "UPDATE players SET gold_spent = gold_spent + 500 WHERE id = $1", x.id)
    assert (how, heard) == ("waits", (402, "Insufficient gold")), ("gold spent meanwhile", how, heard)
    assert await money(env, x) == (earned, spent + 500), "a refused sale takes nothing"
    assert await env.conn.fetchval("SELECT count(*) FROM player_items WHERE player_id = $1", x.id) == 1, (
        "a refused sale leaves no copy")


def test_the_balance_answered_is_the_one_the_debit_left(monkeypatch):
    scene(monkeypatch, the_balance_answered)


def test_mutant_the_balance_from_the_earlier_read(monkeypatch):
    async def body(env):
        env.mp.setattr(main, "purchase_item", remade("purchase_item", (
            '"new_balance": int(_debit.balance),', '"new_balance": balance - price,')))
        await the_balance_answered(env)
    red(monkeypatch, body, "the balance the debit left")


# -- what a purchase answers otherwise ------------------------------------------------------------

async def as_before(env):
    """One caller alone: the answers and rows a purchase gave before these changes."""
    a = await artist(env)
    x, y = await rich(env, 2)
    iid = await item(env, "plain_title", by=a, cap=3, price=101)
    ans = await env.ok(buy(x, "plain_title", expected_price=101))
    assert ans.body == {"status": "purchased", "sku": "plain_title", "price": 101, "new_balance": GOLD - 101}, ans
    assert await money(env, a) == (30, 0), ("30 of 101, rounded down", await money(env, a))
    assert said(await env.call(buy(x, "plain_title"))) == OWNED, "again"
    assert said(await env.call(buy(y, "plain_title", expected_price=99))) == (
        409, {"error": "price_changed", "price": 101}), "a stale price"
    await env.conn.execute("UPDATE shop_items SET stock_limit = -1 WHERE id = $1", iid)
    assert said(await env.call(buy(y, "plain_title"))) == (
        409, "Not for sale yet — the artist hasn't opened sales"), "not open"
    await env.conn.execute("UPDATE shop_items SET stock_limit = 0, price = 5000 WHERE id = $1", iid)
    assert said(await env.call(buy(y, "plain_title"))) == (402, "Insufficient gold: have 1000, need 5000"), "too dear"
    # the artist buys their own item: no royalty, no rate
    own = await item(env, "own_title", by=a, price=10)
    assert said(await env.call(buy(a, "own_title"))) == BOUGHT, "their own item"
    r = await env.conn.fetchrow("SELECT royalty_paid, royalty_rate_pct, royalty_artist_steam_id FROM player_items"
                                " WHERE player_id = $1 AND item_id = $2", a.id, own)
    assert tuple(r) == (0, 0, a.sid) and await money(env, a) == (30, 10), ("their own item", tuple(r))
    # another grant's copy: owned, nothing paid
    free = await item(env, "granted_title")
    await give(env, y, free)
    assert said(await env.call(buy(y, "granted_title"))) == OWNED, "a granted copy"
    assert await money(env, y) == (GOLD, 0), "no gold for a refusal"


def test_control_one_buyer_alone_hears_what_they_heard(monkeypatch):
    scene(monkeypatch, as_before)
