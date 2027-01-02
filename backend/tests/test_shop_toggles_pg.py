"""SHOP-AND-ARTIST 3: two quick presses on colours or nametags both count.

POST /players/{id}/color-toggle and /nametag-toggle read the player's list and
write it back whole. They take the player's row FOR NO KEY UPDATE with that
read now, so the second press reads what the first one wrote. Red before: the
later commit put its own list over the other's.

shop_pg.py says how two callers overlap and what a mutant is.
"""

import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from shop_pg import Req, give, item, main, overlap, red, rich, said, scene, sig  # noqa: E402

# Both routes read the item right after the player: there the first press stands still.
ITEM_READ = "FROM shop_items \nWHERE shop_items.id = "


def toggle(p, what, iid):
    fn = {"color": main.toggle_color, "nametag": main.toggle_nametag_style}[what]
    return lambda db: fn(steam_id=p.sid, request=Req(p.sid), item_id=iid,
                         sig=sig("%s:%s:%d" % (what, p.sid, iid)), db=db)


async def owned(env, p, kind, *skus):
    out = []
    for sku in skus:
        iid = await item(env, sku, kind=kind)
        await give(env, p, iid)
        out.append(iid)
    return out


async def lists(env, p):
    r = await env.conn.fetchrow(
        "SELECT active_color_ids, active_color_id, nametag_style_ids FROM players WHERE id = $1", p.id)
    return list(r["active_color_ids"] or []), r["active_color_id"], list(r["nametag_style_ids"] or [])


async def two_presses(env, what):
    (p,) = await rich(env, 1)
    if what == "color":
        x, y, z = await owned(env, p, "color", "color_t_one", "color_t_two", "color_t_three")
    else:
        x, y, z = await owned(env, p, "nametag", "nametag_t_one", "nametag_t_two", "nametag_t_three")
    at = 0 if what == "color" else 2
    first, second, how, _ = await overlap(env, toggle(p, what, x), toggle(p, what, y), ITEM_READ)
    assert how == "waits", ("the second press waits", what, first, second)
    assert (first, second) == ((200, "added"), (200, "added")), ("both presses", what, first, second)
    got = await lists(env, p)
    assert got[at] == [x, y], ("both stand", what, got)
    # one off and another on at once: both count too
    first, second, how, _ = await overlap(env, toggle(p, what, x), toggle(p, what, z), ITEM_READ)
    assert (first, second, how) == ((200, "removed"), (200, "added"), "waits"), ("both presses", what, first, second)
    got = await lists(env, p)
    assert got[at] == [y, z], ("both stand", what, got)
    if what == "color":
        assert got[1] == y, ("the first colour is the old column's", got)


async def one_of_a_subgroup(env):
    """Two nametag colours pressed at once: one of a subgroup stays, and the bold beside them."""
    (p,) = await rich(env, 1)
    bold, red_, blue = await owned(env, p, "nametag", "nametag_t_bold", "nametag_color_t_red", "nametag_color_t_blue")
    assert said(await env.call(toggle(p, "nametag", bold))) == (200, "added")
    first, second, how, _ = await overlap(env, toggle(p, "nametag", red_), toggle(p, "nametag", blue), ITEM_READ)
    assert (first, second, how) == ((200, "added"), (200, "added"), "waits"), ("one of a subgroup", first, second, how)
    assert (await lists(env, p))[2] == [bold, blue], ("one of a subgroup", await lists(env, p))


async def the_presses(env):
    await two_presses(env, "color")
    await two_presses(env, "nametag")
    await one_of_a_subgroup(env)


def test_two_presses_at_once_both_stand(monkeypatch):
    scene(monkeypatch, the_presses)


def test_mutants_the_list_read_without_the_row(monkeypatch):
    for what in ("color", "nametag"):
        async def body(env, what=what):
            with env.rewriting(re.compile(r"(WHERE players\.steam_id = \S+) FOR NO KEY UPDATE"), r"\1") as hits:
                try:
                    await two_presses(env, what)
                finally:
                    assert hits, ("the mutant reached no statement", what)
        with monkeypatch.context() as mp:
            red(mp, body, "the second press waits")
