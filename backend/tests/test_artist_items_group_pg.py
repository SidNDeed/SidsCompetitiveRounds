"""SHOP-AND-ARTIST 6: an artist's item list counts that artist's copies only.

GET /artist/{id}/items grouped every row of player_items and threw away all but
the artist's items. It groups the copies of the artist's items now; the numbers
are the same. (The index on player_items.item_id that lets it read only those
rows is in migration 497; without it the table is still read once, but no
longer grouped whole.)

The scene takes the statement as the route sends it and asks PostgreSQL how many
rows go into the grouping. shop_pg.py says what a mutant is.
"""

import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from shop_pg import Req, artist, buy, gift, give, item, main, red, remade, rich, said, scene  # noqa: E402

NOW = ('SELECT o.item_id, COUNT(*) AS n, COUNT(*) FILTER (WHERE o.purchase_price = 0) AS gifted "\n'
       '        "           FROM player_items o JOIN shop_items own ON own.id = o.item_id'
       ' AND own.artist_steam_id = :sid "\n'
       '        "           GROUP BY o.item_id) pi')
BEFORE = ('SELECT item_id, COUNT(*) AS n, COUNT(*) FILTER (WHERE purchase_price = 0) AS gifted "\n'
          '        "           FROM player_items GROUP BY item_id) pi')


def items_of(a):
    return lambda db: main.artist_items(steam_id=a.sid, request=Req(a.sid), db=db)


def _nodes(plan):
    yield plan
    for child in plan.get("Plans", ()):
        yield from _nodes(child)


def _grouped(plan):
    """Rows that go into the grouping of player_items, each time it runs."""
    for node in _nodes(plan):
        if node["Node Type"].endswith("Aggregate") and any(
                n.get("Relation Name") == "player_items" for n in _nodes(node)):
            (child,) = node["Plans"]
            return round(child["Actual Rows"])
    raise AssertionError(("no grouping of player_items in the plan", json.dumps(plan)[:600]))


async def the_counts(env):
    a, b = await artist(env), await artist(env)
    ps = await rich(env, 8)
    mine = [await item(env, "mine_%d" % n, by=a, cap=9) for n in range(3)]
    theirs = [await item(env, "theirs_%d" % n, by=b) for n in range(6)]
    house = await item(env, "house_one")
    for iid in theirs + [house]:
        for p in ps:
            await give(env, p, iid)
    for p in ps[:2]:
        assert said(await env.call(buy(p, "mine_0"))) == (200, "purchased")
    assert said(await env.call(gift(a, ps[2], "mine_0"))) == (200, "gifted")
    assert said(await env.call(gift(a, ps[2], "mine_1"))) == (200, "gifted")
    with env.rewriting("FROM shop_items si ", "FROM shop_items si ", where="AS gifted") as sent:
        ans = await env.ok(items_of(a))
    got = {r["sku"]: (r["sold"], r["gifted"], r["earned"], r["stock_limit"]) for r in ans["items"]}
    assert got == {"mine_0": (3, 1, 60, 9), "mine_1": (1, 1, 0, 9), "mine_2": (0, 0, 0, 9)}, ("the numbers", got)
    others = await env.ok(items_of(b))
    assert [(r["sku"], r["sold"], r["gifted"]) for r in others["items"]] == [
        ("theirs_%d" % n, 8, 8) for n in range(6)], ("the other artist's numbers", others["items"])
    assert len(sent) == 1, ("one statement counts", len(sent))
    # the plan of the very statement, for the first artist
    binds = max(int(n) for n in re.findall(r"\$(\d+)", sent[0]))
    plan = json.loads(await env.conn.fetchval("EXPLAIN (ANALYZE, FORMAT JSON) " + sent[0], *[a.sid] * binds))
    rows = _grouped(plan[0]["Plan"])
    copies = await env.conn.fetchval("SELECT count(*) FROM player_items WHERE item_id = ANY($1::bigint[])", mine)
    assert (rows, copies) == (4, 4), ("only this artist's copies are grouped", rows, copies)


def test_an_artists_items_group_only_their_copies(monkeypatch):
    scene(monkeypatch, the_counts, prefix="aitems")


def test_mutant_every_copy_is_grouped(monkeypatch):
    """The statement as it was: the same numbers, over every row of the table."""
    async def body(env):
        env.mp.setattr(main, "artist_items", remade("artist_items", (NOW, BEFORE)))
        await the_counts(env)
    red(monkeypatch, body, "only this artist's copies are grouped", prefix="aitems")
