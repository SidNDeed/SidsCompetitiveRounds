"""SHOP-AND-ARTIST 2: a gift that stored nothing does not say "gifted".

The gift asks whether the receiver owns the item and then inserts ON CONFLICT
DO NOTHING. A copy that comes between the two (a grant of the server, which
takes no lock on the item) left it saying "gifted", with a line in the artist's
log, for a gift that was never given. The insert says what it stored now.

shop_pg.py says what a second connection and a mutant are.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from shop_pg import (DEBITED, GOLD, artist, audits, behind, buy, gift, item, main, money, overlap,  # noqa: E402
                     owners, red, remade, rich, said, scene)

GIVEN, OWNED = (200, "gifted"), (200, "already_owned")


async def a_copy_meanwhile(env):
    a = await artist(env)
    p, q = await rich(env, 2)
    iid = await item(env, "gift_beside_grant", by=a)
    heard, how, ans = await behind(
        env, gift(a, p, "gift_beside_grant"),
        "INSERT INTO player_items (player_id, item_id, purchased_at, purchase_price, royalty_resolved)"
        " VALUES ($1, $2, now(), 7, TRUE)", p.id, iid)
    assert how == "waits", ("the gift meets the other copy", heard)
    assert heard == OWNED, ("nothing was given", heard)
    assert ans.body == {"status": "already_owned", "sku": "gift_beside_grant", "target": p.name}, ans
    assert await audits(env, a) == [], ("no line for a gift not given", await audits(env, a))
    row = await env.conn.fetchrow("SELECT purchase_price, royalty_artist_steam_id FROM player_items"
                                  " WHERE player_id = $1 AND item_id = $2", p.id, iid)
    assert tuple(row) == (7, None), ("the other copy as it was", tuple(row))
    # a gift that is given says so and is logged
    assert said(await env.call(gift(a, q, "gift_beside_grant"))) == GIVEN, "a gift"
    assert await audits(env, a) == [("gift", "gift_beside_grant")], ("one line", await audits(env, a))
    assert said(await env.call(gift(a, q, "gift_beside_grant"))) == OWNED, "the same gift again"
    assert await audits(env, a) == [("gift", "gift_beside_grant")], ("one line", await audits(env, a))
    assert await owners(env, iid) == {p.id, q.id}, "two copies"


async def beside_their_own_purchase(env):
    a = await artist(env)
    (p,) = await rich(env, 1)
    iid = await item(env, "gift_beside_buy", by=a)
    first, second, how, _ = await overlap(env, buy(p, "gift_beside_buy"), gift(a, p, "gift_beside_buy"), DEBITED)
    assert how == "waits", ("the gift waits for the purchase", first, second)
    assert (first, second) == ((200, "purchased"), OWNED), ("the purchase stands", first, second)
    assert await audits(env, a) == [], "no line for a gift not given"
    assert await owners(env, iid) == {p.id} and await money(env, p) == (GOLD, 100), "bought once"


def test_a_gift_beside_another_copy_says_so(monkeypatch):
    async def body(env):
        await a_copy_meanwhile(env)
        await beside_their_own_purchase(env)
    scene(monkeypatch, body)


def test_mutant_the_insert_is_not_asked(monkeypatch):
    async def body(env):
        env.mp.setattr(main, "artist_gift", remade("artist_gift", (
            "    if _given is None:\n", "    if False:\n")))
        await a_copy_meanwhile(env)
    red(monkeypatch, body, "nothing was given")
