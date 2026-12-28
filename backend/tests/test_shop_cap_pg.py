"""SHOP-AND-ARTIST 1: a limited item is not sold beyond its cap.

A purchase and a gift take the item's row FOR NO KEY UPDATE before they count
the copies (main._shop_item_locked), whatever the cap says; an album, which has
no cap, keeps FOR SHARE. Red before: two buyers of the last copy both counted 0
under a lock they held together, and the gift counted under none and judged the
item it had read before its wait.

shop_pg.py says how two callers overlap and what a mutant is.
"""

import asyncio
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from inv_pg import P, STEAM_BASE  # noqa: E402
from shop_pg import (BOUND, COUNTED, GOLD, _parked, _parks, _waiters, artist, audits, behind, buy, gift,  # noqa: E402
                     give, item, ledger, main, money, overlap, owners, red, remade, rich, said, scene, waiting_on)

SOLD_OUT = (409, "Sold out")
GIFT_SOLD_OUT = (409, "Sold out — raise the stock cap first")
NOT_SHIPPED = (409, "This cosmetic has not shipped in the mod yet and cannot be gifted")
BOUGHT = (200, "purchased")
# The lock of the item's row as PostgreSQL gets it, and the weaker one it had.
ALONE, SHARED = "WHERE id = $1 FOR NO KEY UPDATE", "WHERE id = $1 FOR SHARE"


async def _one_sold(env, iid, buyers, heard, price=100):
    """One of the buyers has the copy and paid once; the others paid nothing."""
    have = await owners(env, iid)
    assert len(have) == 1, ("one copy", heard, len(have))
    for b in buyers:
        paid = price if b.id in have else 0
        assert await money(env, b) == (GOLD, paid), ("gold once", heard, await money(env, b))
        assert await ledger(env, b) == ([(-price, "purchase")] if paid else []), ("ledger once", heard)


# -- two buyers of the last copy ------------------------------------------------------------

async def two_buyers(env):
    a = await artist(env)
    x, y = await rich(env, 2)
    iid = await item(env, "cap_two_buyers", by=a, cap=1)
    first, second, how, _ = await overlap(env, buy(x, "cap_two_buyers"), buy(y, "cap_two_buyers"), COUNTED)
    assert how == "waits", ("the second buyer waits", first, second)
    assert (first, second) == (BOUGHT, SOLD_OUT), ("one sale, one sold out", first, second)
    await _one_sold(env, iid, (x, y), (first, second))
    # the next copies are sold as before, one after another
    await env.conn.execute("UPDATE shop_items SET stock_limit = 2 WHERE id = $1", iid)
    assert said(await env.call(buy(y, "cap_two_buyers"))) == BOUGHT, "the raised cap"
    assert len(await owners(env, iid)) == 2, "two copies"


def test_two_buyers_of_the_last_copy_make_one_sale(monkeypatch):
    scene(monkeypatch, two_buyers)


def test_mutant_a_shared_lock_lets_both_buy(monkeypatch):
    async def body(env):
        with env.rewriting(ALONE, SHARED, where="FROM shop_items") as hits:
            try:
                await two_buyers(env)
            finally:
                assert hits, ("the mutant reached no statement", ALONE)
    red(monkeypatch, body, "the second buyer waits")


# -- a buyer and a gift ---------------------------------------------------------------------

async def buyer_then_gift(env):
    a = await artist(env)
    x, y = await rich(env, 2)
    iid = await item(env, "cap_buyer_gift", by=a, cap=1)
    first, second, how, _ = await overlap(env, buy(x, "cap_buyer_gift"), gift(a, y, "cap_buyer_gift"), COUNTED)
    assert how == "waits", ("the gift waits for the sale", first, second)
    assert (first, second) == (BOUGHT, GIFT_SOLD_OUT), ("the sale stands, no gift", first, second)
    assert await owners(env, iid) == {x.id}, "one copy"
    assert await audits(env, a) == [], "a refused gift is not in the artist's log"


async def gift_then_buyer(env):
    a = await artist(env)
    x, y = await rich(env, 2)
    iid = await item(env, "cap_gift_buyer", by=a, cap=1)
    first, second, how, _ = await overlap(env, gift(a, y, "cap_gift_buyer"), buy(x, "cap_gift_buyer"), COUNTED)
    assert how == "waits", ("the sale waits for the gift", first, second)
    assert (first, second) == ((200, "gifted"), SOLD_OUT), ("the gift stands, no sale", first, second)
    assert await owners(env, iid) == {y.id}, "one copy"
    assert await money(env, x) == (GOLD, 0), "no gold for a refused sale"


def test_a_buyer_and_a_gift_share_one_last_copy(monkeypatch):
    async def body(env):
        await buyer_then_gift(env)
        await gift_then_buyer(env)
    scene(monkeypatch, body)


def test_mutant_a_gift_without_the_lock(monkeypatch):
    async def body(env):
        env.mp.setattr(main, "artist_gift", remade("artist_gift", (
            "    _locked = await _shop_item_locked(db, item)\n",
            "    _locked = {c: getattr(item, c) for c in ('artist_steam_id', 'catalog_ready',"
            " 'min_client_version', 'stock_limit')}\n")))
        await buyer_then_gift(env)
    red(monkeypatch, body, "the gift waits for the sale")


# -- the cap set between the first read and the lock -------------------------------------------

async def cap_set_meanwhile(env):
    """Both buyers read the item while it is not open; the artist opens it with one copy."""
    a = await artist(env)
    x, y = await rich(env, 2)
    iid = await item(env, "cap_opened", by=a, cap=-1)
    spot = _parks(env)(COUNTED, "after")
    h = await env.side()
    tr = h.transaction()
    await tr.start()
    await h.execute("UPDATE shop_items SET stock_limit = 1 WHERE id = $1", iid)
    tasks = [asyncio.create_task(env.call(buy(p, "cap_opened"))) for p in (x, y)]
    try:
        for _ in range(200):
            if len(await _waiters(env)) == 2:      # one for the artist, one behind the first
                break
            await asyncio.sleep(0.05)
        assert not any(t.done() for t in tasks), ("both wait for the artist", [t.done() for t in tasks])
        await tr.commit()
        tr = None
        await asyncio.wait_for(spot.parked.wait(), BOUND)
        # one of the two has counted and stands still; the other must not get past the lock
        other = None
        for _ in range(100):
            ended = [t for t in tasks if t.done()]
            if ended or await waiting_on(env, spot.pid, tries=1):
                other = ended
                break
            await asyncio.sleep(0.05)
        assert other == [], ("the other buyer waits", [said(t.result()) for t in other or []])
        spot.release.set()
        heard = [said(r) for r in await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), BOUND)]
        assert sorted(heard) == [BOUGHT, SOLD_OUT], ("one sale, one sold out", heard)
        await _one_sold(env, iid, (x, y), heard)
    finally:
        spot.release.set()
        if tr is not None:
            await tr.rollback()
        await asyncio.gather(*tasks, return_exceptions=True)


def test_a_cap_set_between_the_read_and_the_lock_holds(monkeypatch):
    scene(monkeypatch, cap_set_meanwhile)


def test_mutant_the_lock_chosen_from_the_earlier_read(monkeypatch):
    """FOR NO KEY UPDATE only for an item whose cap was already set when it was first read."""
    async def body(env):
        env.mp.setattr(main, "_shop_item_locked", remade("_shop_item_locked", (
            'if item.kind == "music_album" else', "if (item.stock_limit or 0) <= 0 else")))
        await cap_set_meanwhile(env)
    red(monkeypatch, body, "the other buyer waits")


# -- the gift reads the item under its lock ------------------------------------------------------

async def gift_judged_under_the_lock(env):
    a, b = await artist(env), await artist(env)
    p, q = await rich(env, 2)
    cases = (
        ("gift_given_away", "artist_steam_id = '%s'" % b.sid, (403, "Not your item")),
        ("gift_taken_back", "catalog_ready = FALSE", NOT_SHIPPED),
        ("gift_floor_raised", "min_client_version = '99.0.0'",
         (409, "This item requires a newer mod version than the recipient has used; "
               "they need to update the mod first")),
        ("gift_cap_closed", "stock_limit = 1", GIFT_SOLD_OUT),
    )
    for sku, change, want in cases:
        iid = await item(env, sku, by=a)
        await give(env, q, iid)
        heard, how, _ = await behind(env, gift(a, p, sku), "UPDATE shop_items SET %s WHERE id = $1" % change, iid)
        assert how == "waits", ("the gift waits for the change", sku, heard)
        assert heard == want, ("the row as it stands", sku, heard)
        assert await owners(env, iid) == {q.id}, ("nothing given", sku)
    # an item that is not open for sale can still be given by its artist, and one without a cap
    for sku, cap in (("gift_not_open", -1), ("gift_no_cap", None)):
        iid = await item(env, sku, by=a, cap=cap)
        assert said(await env.call(gift(a, p, sku))) == (200, "gifted"), ("given as before", sku)
        assert await owners(env, iid) == {p.id}, ("given as before", sku)


def test_a_gift_is_judged_by_the_locked_row(monkeypatch):
    scene(monkeypatch, gift_judged_under_the_lock)


def test_mutant_each_field_of_the_gift_from_the_earlier_read(monkeypatch):
    for old, new, sku in (
            ('_locked["artist_steam_id"] != steam_id', "item.artist_steam_id != steam_id", "gift_given_away"),
            ('not _locked["catalog_ready"]', "not item.catalog_ready", "gift_taken_back"),
            ('_client_meets_item_floor(_locked["min_client_version"]',
             "_client_meets_item_floor(item.min_client_version", "gift_floor_raised"),
            ('if _locked["stock_limit"] and _locked["stock_limit"] > 0:', "if item.stock_limit:",
             "gift_cap_closed")):
        async def body(env, old=old, new=new, sku=sku):
            env.mp.setattr(main, "artist_gift", remade("artist_gift", (old, new)))
            try:
                await gift_judged_under_the_lock(env)
            except AssertionError as ex:
                assert sku in str(ex)[:300], ("another case", sku, str(ex)[:300])
                raise
        with monkeypatch.context() as mp:
            red(mp, body, "the row as it stands")


# -- the item is judged before the receiver is looked for --------------------------------------------

async def item_before_receiver(env):
    """One asker alone, as before: an item that has not shipped is refused for what it is, whoever
    the receiver; one that has shipped lets them hear about the receiver."""
    a = await artist(env)
    (b,) = await rich(env, 1)
    await env.conn.execute("INSERT INTO admin_users (steam_id, granted_at) VALUES ($1, NOW())"
                           " ON CONFLICT DO NOTHING", a.sid)
    await env.conn.execute("INSERT INTO player_bans (steam_id, reason, banned_by_steam_id, expires_at)"
                           " VALUES ($1, 'test', $2, NOW() + INTERVAL '30 days')", b.sid, a.sid)
    nobody = P(None, str(STEAM_BASE + 90000), "nobody")
    shut = await item(env, "gift_not_shipped", by=a, ready=False)
    out = await item(env, "gift_shipped", by=a)
    for who, about_them in ((nobody, (404, "Player not found — they need to have used the mod once")),
                            (b, (409, "Banned: participant"))):
        heard = said(await env.call(gift(a, who, "gift_not_shipped")))
        assert heard == NOT_SHIPPED, ("the item before the receiver", who.name, heard)
        heard = said(await env.call(gift(a, who, "gift_shipped")))
        assert heard == about_them, ("a shipped item, then the receiver", who.name, heard)
    assert (await owners(env, shut), await owners(env, out)) == (set(), set()), "nothing given"


def test_an_unshipped_item_is_refused_before_the_receiver_is_looked_for(monkeypatch):
    scene(monkeypatch, item_before_receiver)


def test_mutant_the_item_judged_under_the_lock_only(monkeypatch):
    async def body(env):
        env.mp.setattr(main, "artist_gift", remade("artist_gift", (
            '    if not getattr(item, "catalog_ready", True):\n'
            '        raise HTTPException(status_code=409, detail="%s")\n' % NOT_SHIPPED[1], "")))
        await item_before_receiver(env)
    red(monkeypatch, body, "the item before the receiver")


# -- what the lock lets through -------------------------------------------------------------------

async def others_pass(env):
    a = await artist(env)
    x, y, z = await rich(env, 3)
    iid = await item(env, "pass_title", by=a, cap=5)
    # while a sale stands between count and commit, another grant's insert of the same item goes on
    spot = _parks(env)(COUNTED, "after")
    task = asyncio.create_task(env.call(buy(x, "pass_title")))
    try:
        await _parked(spot, task)
        side = await env.side()
        await side.execute("SET lock_timeout = '3s'")
        try:
            await give(env, z, iid, conn=side)
        except Exception as ex:
            raise AssertionError(("a grant of the same item goes on", type(ex).__name__))
        spot.release.set()
        assert said(await asyncio.wait_for(task, BOUND)) == BOUGHT, "the sale beside a grant"
    finally:
        spot.release.set()
        await asyncio.gather(task, return_exceptions=True)
    assert await owners(env, iid) == {x.id, z.id}, "the sale and the grant"


async def album_buyers_stand_together(env):
    env.mp.setattr(main, "_supported_music_skus", lambda request: ["pass_album"])
    x, y = await rich(env, 2)
    iid = await item(env, "pass_album", kind="music_album")
    first, second, how, _ = await overlap(env, buy(x, "pass_album"), buy(y, "pass_album"),
                                          "FROM shop_items WHERE id = :iid")
    assert how == "done", ("no wait between album buyers", first, second)
    assert (first, second) == (BOUGHT, BOUGHT), ("both have the album", first, second)
    assert await owners(env, iid) == {x.id, y.id}, "both have the album"


def test_the_lock_lets_foreign_keys_and_album_buyers_through(monkeypatch):
    async def body(env):
        await others_pass(env)
        await album_buyers_stand_together(env)
    scene(monkeypatch, body)


def test_mutant_an_album_under_the_strong_lock(monkeypatch):
    async def body(env):
        env.mp.setattr(main, "_shop_item_locked", remade("_shop_item_locked", (
            'if item.kind == "music_album" else', "if False else")))
        await album_buyers_stand_together(env)
    red(monkeypatch, body, "no wait between album buyers")


def test_mutant_the_strongest_lock_stops_a_grant(monkeypatch):
    async def body(env):
        with env.rewriting(ALONE, "WHERE id = $1 FOR UPDATE", where="FROM shop_items"):
            await others_pass(env)
    red(monkeypatch, body, "a grant of the same item goes on")
