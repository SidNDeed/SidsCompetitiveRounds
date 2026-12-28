"""A held 1v1 report (a ranked game that nobody finished, REPORT_UNFINISHED): what
staff see of it, and what is left of it after one of its two players deletes the
account. On live PostgreSQL; the FFA and 2v2 half is test_delete_held_reports_pg,
whose helpers this file uses.

(a) Staff see the players, the score and why it was not recorded. Accept and
    Credit refuse it, Discard closes it. After the deletion nothing of the player
    is left in the row or in what staff read: not the Steam id, not the name, not
    a text or a number that holds one of them. The other player stays whole, and
    no new report that names the account is held.
(b) Every leaf of the 1v1 report is looked at: with one leaf at a time out of
    main's table, that leaf and no other keeps what it held.
(c) Every table that knows the modes has its line for 1v1: without one of them the
    row is not what (a) asks, or the list cannot read it.

The bodies are built from schemas.MatchReport itself, so a field the model gains
later is planted, and judged, without a word here. They go to the capture as they
are: an api of another day may have held what today's model empties. What the row
must look like afterwards is written down in cleaned(), which asks main nothing.
"""
import datetime
import itertools
import json
import os
import re
import sys
import typing
import uuid

import pytest
from pydantic import BaseModel

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))
sys.path.insert(0, HERE)

import cf_asm  # noqa: E402
import test_delete_held_reports as pure  # noqa: E402
import test_delete_held_reports_pg as dhr  # noqa: E402
import test_leave_free_1_pg as LF  # noqa: E402
import main  # noqa: E402
import schemas  # noqa: E402

MODEL = schemas.MatchReport
SEATS = ("player1", "player2")
# Short enough for the smallest text of the model (region, 8), and in no uuid,
# no region code and no card rarity.
NAMES = ("Qz1xAa", "Qz1xBb")
PLAIN = {str: "x", int: 1, float: 1.0, bool: False, datetime.datetime: "2026-12-24T00:00:00+00:00",
         uuid.UUID: "0e430000-0000-4000-8000-000000000108"}
SCORE = {("p1_rounds_won",): 2, ("p2_rounds_won",): 3}
SAID = "The game was not finished: its winner has too few rounds, so it was not recorded. [unfinished_game]"
LEFT = "the row is not the report without the player"
_ids = itertools.count(cf_asm.STEAM_BASE + 436_000)


# -- bodies from the model --------------------------------------------------------

def build(value):
    """A body of the model whose leaf at `path` is value(path, type); a list holds one entry."""
    def of(ann, path):
        ann = pure._unwrap(ann)
        if typing.get_origin(ann) is list:
            return [of(typing.get_args(ann)[0], path + (0,))]
        if isinstance(ann, type) and issubclass(ann, BaseModel):
            return {name: of(f.annotation, path + (name,)) for name, f in ann.model_fields.items()}
        return value(path, ann)
    return of(MODEL, ())


def at(node, path):
    for step in path:
        node = node[step]
    return node


BOUND = {pure._concrete(p): longest for p, _kind, longest in pure.model_leaves(MODEL)}


def _reads(path):
    """Whether the reader of a held body takes a Steam id as the number at that leaf."""
    try:
        main._qdig_strict_model(MODEL, build(lambda p, kind: cf_asm.STEAM_BASE if p == path else PLAIN[kind]))
        return True
    except main._QdigMalformed:
        return False


NUMBERS = {pure._concrete(p) for p, kind, _longest in pure.model_leaves(MODEL)
           if kind in (int, float) and _reads(pure._concrete(p))}


def told(sids, gone, reporter, room, numbers=False):
    """A report in which every text names the player of seat `gone`; the other
    player's name holds that id too. `numbers`: every number that can hold the id
    does, the totals of points among them, and the list then reads no score."""
    def value(path, kind):
        if path[-1] == "steam_id":
            return sids[SEATS.index(path[0])]
        if path == ("reported_by_steam_id",):
            return sids[reporter]
        if path == ("photon_room_id",):
            return room
        if path[-1] == "display_name":
            seat = SEATS.index(path[0])
            return NAMES[seat] if seat == gone else "%s %s" % (NAMES[seat], sids[gone])
        if kind is str:
            both = "%s %s" % (NAMES[gone], sids[gone])
            return both if BOUND[path] is None or len(both) <= BOUND[path] else NAMES[gone]
        if numbers and path in NUMBERS:
            return int(sids[gone])
        return SCORE.get(path, PLAIN[kind])
    return build(value)


def cleaned(body, sid, gone):
    """The body without the player of seat `gone`, leaf by leaf."""
    name, stands = NAMES[gone].casefold(), "[deleted participant %d]" % (gone + 1)

    def of(node, path):
        if isinstance(node, dict):
            return {k: of(v, path + (k,)) for k, v in node.items()}
        if isinstance(node, list):
            return [of(v, path + (i,)) for i, v in enumerate(node)]
        if path == (SEATS[gone], "steam_id") or (path == ("reported_by_steam_id",) and node == sid):
            return stands
        if path == (SEATS[gone], "display_name"):
            return "[Deleted User]"
        if type(node) is str and (sid in node or name in node.casefold()):
            return "[gone]" if path[-1] in ("region", "card_rarity") else "[removed: named a deleted user]"
        if type(node) is int and sid in str(node):
            return (1 if path[-1] in ("pick_order", "round_number")
                    else -1 if path[-1].endswith("_game_points") else 0)
        return node
    return of(body, ())


# -- the database -----------------------------------------------------------------

async def two_players(env):
    """[(players.id, Steam id)] of two new accounts with the names above."""
    out = []
    for name in NAMES:
        sid = str(next(_ids))
        assert main._mod_target_ok(sid), sid
        out.append((await env.conn.fetchval(
            "INSERT INTO players (steam_id, display_name) VALUES ($1, $2) RETURNING id", sid, name), sid))
    return out


async def keep(env, players, gone, reporter, room, numbers=False):
    """Held by the server's own capture, as submit_match asks for it: (its answer, the row)."""
    me = players[reporter][0]
    async with env.sm() as db:
        said = await main._quarantine_report(
            db, mode="1v1", reason=main.REPORT_UNFINISHED, status_code=409,
            payload=told([sid for _, sid in players], gone, reporter, room, numbers), group_id=me,
            photon_room_id=room, reporter_id=me, player_ids=[pid for pid, _ in players])
    qid = await env.conn.fetchval(
        "SELECT id FROM match_report_quarantine WHERE mode = '1v1' AND photon_room_id = $1", room)
    return said, None if qid is None else str(qid)


async def outputs(env):
    """What staff read: the digest and the Admin list."""
    async def digest(db):
        return await main.internal_quarantine_digest(
            hw=None, after_at=None, after_id=None, x_internal_key=dhr.IKEY, db=db)

    async def listing(db):
        return await main.admin_list_quarantine(
            admin_steam_id=dhr.ADMIN, hmac_signature=dhr.asig("quarantine", "list"), db=db)
    out = {}
    for name, fn in (("digest", digest), ("list", listing)):
        async def go(fn=fn):
            async with env.sm() as db:
                return await fn(db)
        a = await env._call(go)
        assert a.status == 200, (name, a)
        out[name] = json.dumps(a.body, default=str)
    return out


async def deleted(env, gone, room, reporter=None):
    """A held report, and the row once its player of seat `gone` has deleted the account
    and the walk has passed: (the row, its Steam ids)."""
    players = await two_players(env)
    sids = [sid for _, sid in players]
    said, qid = await keep(env, players, gone, gone if reporter is None else reporter, room, numbers=True)
    assert said == "recorded" and qid is not None, said
    was = (await dhr.snap(env, qid))[1]
    assert sids[gone] in was and NAMES[gone] in was, "premise: the row names the player"
    await dhr.delete(env, sids[gone])                  # it asserts the answer "anonymized"
    res = await dhr.scrub(env)
    assert res["closed"] == 1, res
    now = json.loads((await dhr.snap(env, qid))[1])
    assert now == cleaned(json.loads(was), sids[gone], gone), (LEFT, now)
    return qid, sids


# -- (a) the row, and what staff read of it ---------------------------------------

@pytest.mark.parametrize("gone", range(2), ids=SEATS)
def test_a_held_1v1_report_loses_the_player_who_deletes_the_account(monkeypatch, gone):
    async def body(env):
        players = await two_players(env)
        sids, other = [sid for _, sid in players], 1 - gone
        sid, name = sids[gone], NAMES[gone]
        rows = {}
        for reporter in (gone, other):        # the leaver's own report, and the other player's
            said, qid = await keep(env, players, gone, reporter, "ranked_dh1_12000%d_r5" % reporter)
            assert said == "recorded" and qid is not None, said
            await env.conn.execute("UPDATE match_report_quarantine SET review_note = $2 WHERE id = $1",
                                   uuid.UUID(qid), "asked %s about it" % name)
            rows[qid] = (reporter, await dhr.snap(env, qid))
            assert sid in rows[qid][1][1] and name in rows[qid][1][1], "premise: the row names the player"
            shown = await dhr.listed(env, qid)
            assert (shown["score"], shown["reason"]) == ("%s 2 | %s 3" % NAMES, SAID), shown
            assert not shown["can_accept"] and shown["accept_blocked_reason"] == dhr.T["word"], shown
        assert name in (await outputs(env))["digest"], "premise: staff see the name"

        await dhr.delete(env, sid)
        before = await outputs(env)
        dhr.assert_hidden(before, [sid, name], "before the walk: ")
        res = await dhr.scrub(env)
        assert (res["walk_done"], res["closed"], res["walk_rows"], res["walk_entries"]) == (True, 1, 2, 2), res
        after = await outputs(env)
        dhr.assert_hidden(after, [sid, name], "after the walk: ")
        dhr.assert_same(before, after)

        names = tuple("deleted player"[:12] if k == gone else NAMES[k] for k in range(2))
        for qid, (reporter, (rest, was, _note, _rec)) in rows.items():
            rest2, now, note, rec = await dhr.snap(env, qid)
            assert json.loads(now) == cleaned(json.loads(was), sid, gone), (LEFT, reporter)
            whole = (await dhr.whole(env, qid)).casefold()
            assert sid not in whole and name.casefold() not in whole, "the row still names the player"
            assert sids[other] in now, "the player who stays is gone too"
            assert (rest2, note) == (rest, main.QSCRUB_TEXT_GONE)
            assert json.loads(rec) == {
                "v": 1, "slots": [gone + 1], "refs": [], "room_hidden": False,
                "owned": {"reported_by_steam_id": gone + 1} if reporter == gone else {}}
            shown = await dhr.listed(env, qid)
            assert (shown["score"], shown["reason"]) == ("%s 2 | %s 3" % names, SAID), (
                "the report cannot be read any more", shown)
            assert shown["accept_blocked_reason"] == dhr.T["word"], shown

        first, second = rows
        for kind in ("accept", "credit"):
            a = await dhr.act(env, kind, first)
            assert (a.status, a.body) == (409, dhr.T["word"]), (kind, a)
        a = await dhr.act(env, "discard", first)
        assert a.status == 200 and a.body["status"] == "discarded", a
        assert await env.conn.fetchval(
            "SELECT status FROM match_report_quarantine WHERE id = $1", uuid.UUID(second)) == "pending"

        # And no new report that names the deleted account is held.
        assert await keep(env, players, gone, other, "ranked_dh1_999999_r5") == ("deleted", None)
    dhr.run_env(monkeypatch, body)


# -- (b) one planted change for each leaf -----------------------------------------

@pytest.mark.parametrize("gone", range(2), ids=SEATS)
def test_every_leaf_of_a_held_1v1_report_is_looked_at(monkeypatch, gone):
    async def body(env):
        players = await two_players(env)
        sid = players[gone][1]
        said, qid = await keep(env, players, gone, gone, "ranked_dh1_130000_r5", numbers=True)
        assert said == "recorded", said
        text0 = (await dhr.snap(env, qid))[1]
        was = json.loads(text0)
        want = cleaned(was, sid, gone)
        leaves = [p for p, v in pure.leaf_items(was) if at(want, p) != v]
        # The plants reach every text of the model but the room, the other player's id,
        # a time and a uuid, and every number that can hold an id.
        assert {p for p, v in pure.leaf_items(was) if type(v) is str} - set(leaves) == {
            ("photon_room_id",), (SEATS[1 - gone], "steam_id"), ("started_at",), ("session_uuid",)}, (
                "a text of the model holds no plant")
        assert NUMBERS and NUMBERS <= set(leaves)

        async def walk():
            """The body after a walk over the row as it was first held."""
            await env.conn.execute(
                "UPDATE match_report_quarantine SET payload = $2::text::jsonb, scrub_record = NULL WHERE id = $1",
                uuid.UUID(qid), text0)
            for statement in ("DELETE FROM deleted_steam_ids WHERE steam_id_hash = $1",
                              "INSERT INTO deleted_steam_ids (steam_id_hash) VALUES ($1)"):      # owed a whole walk again
                await env.conn.execute(statement, main._hash_steam_id(sid))
            res = await dhr.scrub(env)
            assert res["closed"] == 1, res
            return json.loads((await dhr.snap(env, qid))[1])

        await dhr.delete(env, sid)
        assert await walk() == want
        unseen = []
        for leaf in leaves:
            fn, blind = (("_qscrub_number_floor", None) if type(at(was, leaf)) is int
                         else ("_qscrub_path_class", "room"))
            real = getattr(main, fn)
            with monkeypatch.context() as m:
                m.setattr(main, fn, lambda mode, path: blind if path == leaf else real(mode, path))
                got = await walk()
            off = {p for p, v in pure.leaf_items(got) if at(want, p) != v}
            # Without the leaver's own name the texts that hold the name alone stay too.
            if at(got, leaf) != at(was, leaf) or (off != {leaf} and leaf != (SEATS[gone], "display_name")):
                unseen.append((leaf, sorted(off)))
        assert unseen == [], "a leaf whose loss changes nothing, or changes more than itself"
        assert await walk() == want     # control
    dhr.run_env(monkeypatch, body)


# -- (c) one planted change for each table ----------------------------------------

@pytest.mark.parametrize("table", ["_QSCRUB_SEATS", "_QSCRUB_REF_FIELDS", "_QSCRUB_LEAF_CLASS", "_QSCRUB_NUMBER_FLOOR"])
def test_without_its_1v1_line_a_table_leaves_the_player_in_the_row(monkeypatch, table):
    async def body(env):
        with monkeypatch.context() as m:
            m.delitem(getattr(main, table), "1v1")
            assert await LF.red_at(LEFT, deleted, env, 0, "ranked_dh1_140000_r5"), "the mutant is not red"
        await deleted(env, 0, "ranked_dh1_150000_r5")                  # control
        await deleted(env, 0, "ranked_dh1_160000_r5", reporter=1)
    dhr.run_env(monkeypatch, body)


def test_without_its_1v1_line_the_list_cannot_read_the_report(monkeypatch):
    async def body(env):
        _said, qid = await keep(env, await two_players(env), 0, 1, "ranked_dh1_170000_r5")
        with monkeypatch.context() as m:
            m.delitem(main._QDIG_SIDE_SHAPES, "1v1")
            shown = await dhr.listed(env, qid)
            assert shown["score"] == "" and shown["reason"].startswith("The stored report cannot be read"), shown
        shown = await dhr.listed(env, qid)                              # control
        assert (shown["score"], shown["reason"]) == ("%s 2 | %s 3" % NAMES, SAID), shown
    dhr.run_env(monkeypatch, body)


def test_a_body_that_is_not_handed_over_gives_its_ids_by_statement(monkeypatch):
    """A body above the size bound is not read by the list; its Steam ids come from main._QSCRUB_SQL_SLOT_REFS,
    so that the names of a deleted player are hidden there too."""
    async def asked(env, qid):
        async with env.sm() as db:
            return await main._qscrub_open_ids_by_sql(db, [qid])

    async def body(env):
        players = await two_players(env)
        _said, qid = await keep(env, players, 0, 1, "ranked_dh1_180000_r5")
        assert await asked(env, qid) == {qid: {sid for _, sid in players}}
        cut = re.sub(r",\s+CASE WHEN jsonb_typeof\(q\.payload->'player[12]'.*?END AS player[12]", "",
                     main._QSCRUB_SQL_SLOT_REFS, flags=re.S)
        assert "player" not in cut and "AS duo_b" in cut, cut
        monkeypatch.setattr(main, "_QSCRUB_SQL_SLOT_REFS", cut)
        with pytest.raises(KeyError):                                  # the planted change
            await asked(env, qid)
    dhr.run_env(monkeypatch, body)


@pytest.mark.parametrize("p1,p2,winner", [(3, 2, 0), (0, 1, 1), (2, 2, None), ("3", 2, None), (None, 2, None)])
def test_the_winner_is_the_side_with_more_rounds(p1, p2, winner):
    """The 1v1 report names no winner. A body whose rounds say none is not read (the word "winner")."""
    sids = [str(cf_asm.STEAM_BASE + 435_000 + k) for k in range(2)]
    pl = dict(told(sids, 0, 1, "ranked_dh1_190000_r5"), p1_rounds_won=p1, p2_rounds_won=p2)
    pl["player2"]["display_name"] = NAMES[1]
    got = main._qdig_read_body({"id": "r1", "mode": "1v1", "payload": json.dumps(pl), "photon_room_id": None})
    if winner is None:
        assert (got["ok"], got["why"]) == (False, "winner"), got
    else:
        assert got["ok"] and got["shape"] == "1v1" and [s["won"] for s in got["sides"]] == [
            k == winner for k in range(2)], got
