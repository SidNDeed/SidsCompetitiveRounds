"""SHOP-AND-ARTIST 4: the start check of a match does not rename the opponent.

POST /series/preflight carries two names and one signature over the two ids.
Both clients send themselves as p1, so p1's name is the caller's own word and
p2's is what the caller's client holds of the other. p2's name counts for a new
row and for a row that has no name yet; a name already there stays, and so does
last_seen, which says when a player was here. Red before: any name for p2 was
written over theirs.

The signature is asked first: a call without it reads no row, waits for no
lock and marks nobody as online.

Who is ranked and which series is found is no matter of names: `the_answers`
runs every kind of start check with the right names, with wrong ones and with
none, and hears the same.

shop_pg.py says what a second connection and a mutant are.
"""

import asyncio
import os
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from shop_pg import _settle, main, red, remade, said, scene, sig  # noqa: E402

NEW_SID = 76561190040690000          # invented ids that no players row holds
KEY_SQL = "SELECT pg_advisory_xact_lock(hashtext($1))"


def check(a, b, *, a_name=None, b_name=None, room="private_room", signed=True):
    """The start check that player `a`'s client sends about itself and `b` (steam ids)."""
    lo, hi = sorted([a, b])
    mark = sig("preflight:%s:%s" % (lo, hi)) if signed else "0" * 64
    return lambda db: main.series_preflight(p1_steam_id=a, p2_steam_id=b, sig=mark, p1_name=a_name,
                                            p2_name=b_name, room_id=room, db=db)


async def row(env, sid):
    r = await env.conn.fetchrow("SELECT display_name, last_seen FROM players WHERE steam_id = $1", sid)
    return None if r is None else (r["display_name"], r["last_seen"])


async def ready(env, n):
    """n players who have ranked switched on, as a first contact leaves them."""
    ps = await env.players(n)
    await env.conn.execute("UPDATE players SET ranked_enabled = TRUE WHERE id = ANY($1::uuid[])", [p.id for p in ps])
    return ps


async def _seen_long_ago(env, *ps):
    await env.conn.execute("UPDATE players SET last_seen = now() - interval '9 days' WHERE id = ANY($1::uuid[])",
                           [p.id for p in ps])


# -- names -------------------------------------------------------------------------------------

async def the_names(env):
    a, b = await ready(env, 2)
    await _seen_long_ago(env, a, b)
    was = await row(env, b.sid)
    ans = await env.ok(check(a.sid, b.sid, a_name="A by themselves", b_name="A name for B"))
    assert ans["status"] == "created", ans
    assert await row(env, b.sid) == was, ("the opponent keeps their name", await row(env, b.sid))
    name, seen = await row(env, a.sid)
    assert name == "A by themselves", ("p1 names themselves", name)
    assert seen > was[1], ("p1 was here", seen)
    # the other client's own check: now it is their word
    await env.ok(check(b.sid, a.sid, a_name="B by themselves", b_name="A name for A"))
    assert (await row(env, b.sid))[0] == "B by themselves", ("p1 names themselves", await row(env, b.sid))
    assert (await row(env, a.sid))[0] == "A by themselves", ("the opponent keeps their name", await row(env, a.sid))


async def no_name_yet(env):
    """A row whose name is its bare id, or blank, is healed by any real name."""
    a, b, c = await ready(env, 3)
    for p, stored in ((b, b.sid), (c, "  ")):
        await env.conn.execute("UPDATE players SET display_name = $2 WHERE id = $1", p.id, stored)
        await env.ok(check(a.sid, p.sid, a_name="A", b_name=p.sid))
        assert (await row(env, p.sid))[0] == stored, ("an id is no name", await row(env, p.sid))
        await env.ok(check(a.sid, p.sid, a_name="A", b_name="Healed"))
        assert (await row(env, p.sid))[0] == "Healed", ("a row without a name is named", stored, await row(env, p.sid))
        await env.ok(check(a.sid, p.sid, a_name="A", b_name="Renamed"))
        assert (await row(env, p.sid))[0] == "Healed", ("the opponent keeps their name", await row(env, p.sid))
    # a row made by the check takes the name it is given, p1's or p2's; without one it holds the id
    new = [str(NEW_SID + n) for n in range(1, 5)]
    await env.ok(check(new[0], new[1], a_name="New one", b_name="New two"))
    await env.ok(check(new[2], new[3]))
    got = [(await row(env, s))[0] for s in new]
    assert got == ["New one", "New two", new[2], new[3]], ("a new row is named", got)


def test_the_opponent_keeps_their_name(monkeypatch):
    async def body(env):
        await the_names(env)
        await no_name_yet(env)
    scene(monkeypatch, body)


def test_mutant_the_name_of_the_other_counts(monkeypatch):
    async def body(env):
        env.mp.setattr(main, "series_preflight", remade("series_preflight", (", told_by_another=True)", ")")))
        await the_names(env)
    red(monkeypatch, body, "the opponent keeps their name")


def test_mutant_the_name_of_the_other_never_counts(monkeypatch):
    async def body(env):
        env.mp.setattr(main, "get_or_create_player", remade("get_or_create_player", (
            "if clean and not (told_by_another and _clean_display_name(player.display_name, steam_id)):",
            "if clean and not told_by_another:")))
        await no_name_yet(env)
    red(monkeypatch, body, "a row without a name is named")


def test_mutant_last_seen_of_the_other_moves(monkeypatch):
    async def body(env):
        env.mp.setattr(main, "get_or_create_player", remade("get_or_create_player", (
            "            if not told_by_another:\n", "            if True:\n")))
        await the_names(env)
    red(monkeypatch, body, "the opponent keeps their name")


# -- the signature first ------------------------------------------------------------------------

async def signature_first(env):
    a, b = await ready(env, 2)
    before = await row(env, a.sid), await row(env, b.sid)
    main._presence_seen.clear()
    h = await env.side()
    tr = h.transaction()
    await tr.start()
    await h.execute(KEY_SQL, b.sid)                 # as a ban or the deletion of b holds it
    held = h.get_server_pid()
    tasks = []
    try:
        for call, want in ((check(a.sid, b.sid, a_name="X", b_name="Y", signed=False), (403, "Invalid signature")),
                           (check(b.sid, b.sid, signed=False), (400, "Players must be distinct"))):
            tasks.append(asyncio.create_task(env.call(call)))
            how, _w = await _settle(env, tasks[-1], by=held)
            assert how == "done", ("answered without a wait", want)
            assert said(tasks[-1].result()) == want, ("refused", said(tasks[-1].result()))
        assert main._presence_seen == {}, ("nobody is marked online", list(main._presence_seen))
        # the signed one waits there, so the two above were really in front of the lock
        tasks.append(asyncio.create_task(env.call(check(a.sid, b.sid))))
        how, _w = await _settle(env, tasks[-1], by=held)
        assert how == "waits", ("the signed check waits for the key", said(tasks[-1].result()) if how == "done" else "")
        assert list(main._presence_seen) == [a.sid], ("the caller is marked online", list(main._presence_seen))
    finally:
        await tr.rollback()
        got = await asyncio.gather(*tasks, return_exceptions=True)
    assert said(got[-1]) == (200, "created"), ("the signed check", said(got[-1]))
    assert (await row(env, a.sid))[0] == before[0][0] and await row(env, b.sid) == before[1], "no name was written"


def test_the_signature_is_asked_first(monkeypatch):
    scene(monkeypatch, signature_first)


SIGNED = '''    if not hmac.compare_digest(sig, expected):
        print(f"[PREFLIGHT-DIAG] reject: bad HMAC for {a} vs {b} (got {sig[:12]}...)")
        raise HTTPException(status_code=403, detail="Invalid signature")
'''
AFTER = '''        return {"status": "not_ranked"}   # no rated series with a deleted account, and no row for it
    # The caller's nicknames,'''


def test_mutant_the_signature_after_the_locks(monkeypatch):
    async def body(env):
        env.mp.setattr(main, "series_preflight", remade("series_preflight", (SIGNED, ""), (
            AFTER, AFTER.replace("\n", "\n" + SIGNED, 1))))
        await signature_first(env)
    red(monkeypatch, body, "answered without a wait")


# -- who is ranked, which series ------------------------------------------------------------------

NAMES = (("right", lambda p: p.name), ("wrong", lambda p: "Someone else"), ("none", lambda p: None))


async def _played(env, a, b, **series):
    """An active series of the pair with one game won, last active a moment ago."""
    sid = uuid.uuid4()
    await env.conn.execute(
        "INSERT INTO ranked_series (id, player1_id, player2_id, p1_series_wins, p2_series_wins, status,"
        " created_at, last_activity_at, live_p1_points, live_p2_points, is_tournament, is_private)"
        " VALUES ($1, $2, $3, 1, 0, $4, now(), now(), 0, 0, FALSE, TRUE)",
        sid, a.id, b.id, series.get("status", "active"))
    return sid


async def the_answers(env):
    """Every kind of start check, asked with three sets of names; each asks pairs of its own."""
    heard = {}
    for names, of in NAMES:
        async def ask(a, b, room="private_room"):
            ans = await env.call(check(a.sid, b.sid, a_name=of(a), b_name=of(b), room=room))
            assert ans.status == 200, ("a start check", names, ans)
            return ans

        async def series_of(ans):
            return None if not ans.get("series_id") else tuple(await env.conn.fetchrow(
                "SELECT player1_id, player2_id, status, is_private, COALESCE(is_tournament, FALSE) FROM ranked_series"
                " WHERE id = CAST($1 AS uuid)", ans["series_id"]))

        out = {}
        a, b = await ready(env, 2)
        first = await ask(a, b)
        assert await series_of(first) == (a.id, b.id, "active", True, False), ("a private room", names)
        again, other = await ask(a, b), await ask(b, a)
        out["the same pair again"] = (first["status"], again["status"], other["status"],
                                      {x["series_id"] for x in (first, again, other)} == {first["series_id"]})
        a, b = await ready(env, 2)
        got = await ask(a, b, room="ranked_abc")
        assert await series_of(got) == (a.id, b.id, "active", False, False), ("a queue room", names)
        out["a queue room"] = got["status"]
        a, b = await ready(env, 2)
        sid = await _played(env, b, a)
        got = await ask(a, b)
        out["a series under way"] = (got["status"], got["series_id"] == str(sid), got["p1_steam_id"] == b.sid,
                                     got["p1_wins"], got["p2_wins"])
        a, b = await ready(env, 2)
        sid = await _played(env, a, b, status="completed")
        got = await ask(a, b)
        out["a finished series"] = (got["status"], got["series_id"] != str(sid))
        for who in ("p1", "p2"):
            a, b = await ready(env, 2)
            await env.conn.execute("UPDATE players SET ranked_enabled = FALSE WHERE id = $1",
                                   (a if who == "p1" else b).id)
            out[who + " has ranked off"] = (await ask(a, b)).body["status"]
            out[who + " has ranked off, queue room"] = (await ask(a, b, room="ranked_xyz")).body["status"]
            a, b = await ready(env, 2)
            await env.conn.execute(
                "INSERT INTO player_bans (id, steam_id, reason, banned_by_steam_id, banned_at, expires_at)"
                " VALUES ($1, $2, 'other', $3, now(), now() + interval '1 day')", uuid.uuid4(), (a if who == "p1" else b).sid, str(NEW_SID))
            out[who + " is banned"] = (await ask(a, b)).body
        heard[names] = out
    assert heard["right"] == heard["wrong"] == heard["none"], ("names decide nothing", heard)
    want = {"the same pair again": ("created", "exists", "exists", True), "a queue room": "created",
            "a series under way": ("exists", True, True, 1, 0), "a finished series": ("created", True)}
    for who in ("p1", "p2"):
        want[who + " has ranked off"] = "not_ranked"
        want[who + " has ranked off, queue room"] = "created"
        want[who + " is banned"] = {"status": "not_ranked"}
    assert heard["right"] == want, ("the answers of a start check", heard["right"])


def test_control_who_is_ranked_and_which_series_do_not_change(monkeypatch):
    """Green before and after the change."""
    scene(monkeypatch, the_answers)
