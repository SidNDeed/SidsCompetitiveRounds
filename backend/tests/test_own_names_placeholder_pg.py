"""OWN-NAMES 5: "Opponent" told by another client is no name.

The client writes "Opponent" where the other player has no nickname, and the
1v1 report and the start check send it as it stands. A told name counts for a
row that has none, and then stays, so this word would stay for good on a
player who never calls. Red before: the row is named "Opponent". A player who
calls themselves so keeps the name.

shop_pg.py says what a scene and a mutant are. All ids are invented.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from shop_pg import main, red, remade, scene  # noqa: E402

NEW = "76561190040690031"               # no players row holds it
RULE = 'if told_by_another and (display_name or "").strip() == "Opponent":'


async def named(env, sid, name, **kw):
    """The row's name after one call of get_or_create_player."""
    async def call(db):
        await main.get_or_create_player(db, sid, name, **kw)
        await db.commit()
    await env.ok(call)
    return await env.conn.fetchval("SELECT display_name FROM players WHERE steam_id = $1", sid)


async def the_word(env):
    for name, want in (("Opponent", NEW), (" Opponent ", NEW), ("A real name", "A real name"),
                       ("Opponent", "A real name")):
        got = await named(env, NEW, name, told_by_another=True)
        assert got == want, ("the word names nobody", name, got, want)


def test_the_word_for_no_nickname_names_nobody(monkeypatch):
    scene(monkeypatch, the_word, prefix="own")


def test_control_their_own_word_counts(monkeypatch):
    """Green before and after the change."""
    async def body(env):
        (p,) = await env.players(1)
        assert await named(env, p.sid, "Opponent") == "Opponent", "a player may call themselves so"
    scene(monkeypatch, body, prefix="own")


def test_mutant_the_word_counts(monkeypatch):
    async def body(env):
        env.mp.setattr(main, "get_or_create_player", remade("get_or_create_player", (RULE, "if False:")))
        await the_word(env)
    red(monkeypatch, body, "the word names nobody", prefix="own")
