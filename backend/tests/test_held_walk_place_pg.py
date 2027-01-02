"""The walk that takes a deleted account's name out of held reports, on PostgreSQL: it keeps its place in the database, and a
report that it has judged before is left as it is from a hash.

  HW1  a process that starts anew after every batch goes on where the last one stopped, and the walk ends;
  HW2  a deletion that no walk has begun for sends it to the first report again;
  HW3  a report that was locked against a batch is not passed over: the place stays before it, and the next walk takes it;
  HW4  a report that needs nothing is judged once: the next walk builds no form for it;
  HW5  a deletion that names it is judged again and written.
QAPPLY_TEST_PG_DSN or CF_TEST_PG_DSN names the database, as for test_delete_held_reports_pg.py, whose kit this uses."""
import os
import sys
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, "..", "api"), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import test_delete_held_reports_pg as D  # noqa: E402

import main  # noqa: E402
from mail_watch_kit import mutant, red  # noqa: E402

PASS = "_quarantine_scrub_pass"


def one_a_pass(mp):
    """One report a batch and one batch a pass, so that each pass has a place of its own."""
    mp.setattr(main, "_QSCRUB_SQL_PAGE", main._QSCRUB_SQL_PAGE.replace("LIMIT 100", "LIMIT 1"))
    mp.setattr(main, "_QSCRUB_BUDGET_S", 0.0)


async def new_process(env, mp):
    """A pass of a process that remembers no walk."""
    mp.setattr(main, "_QSCRUB_WALK", {"cursor": None, "owed": None, "clean": True, "rows": 0, "entries": 0})
    return await D.scrub(env)


async def in_order(env, n):
    """n held reports as the walk meets them: [(lobby, id)]."""
    return sorted([await D.held(env, plant=None) for _ in range(n)], key=lambda r: uuid.UUID(r[1]))


async def places(env):
    return {str(r[0]) for r in await env.conn.fetch("SELECT DISTINCT held_walked_to FROM deleted_steam_ids"
                                                    " WHERE held_rewritten_at IS NULL")}


async def body_of(env, qid):
    return (await D.snap(env, qid))[1]


async def restarted(env, mp):
    made = await in_order(env, 3)
    for lob, _q in made:
        await D.delete(env, lob.sids[3])
    one_a_pass(mp)
    for _lob, qid in made:
        res = await new_process(env, mp)
        assert res["batches"] == 1 and not res["walk_done"] and await places(env) == {qid}, ("HW1", qid, res, await places(env))
    last = await new_process(env, mp)
    assert last["walk_done"] and last["closed"] == 3, ("HW1", last)
    for lob, qid in made:
        assert lob.sids[3] not in await body_of(env, qid), ("HW1", "named after the walk", qid)


async def begun_anew(env, mp):
    (one, q1), (two, _q2) = await in_order(env, 2)
    await D.delete(env, two.sids[3])
    one_a_pass(mp)
    await new_process(env, mp)
    assert await places(env) == {q1}, ("a place after the first report", await places(env))
    await D.delete(env, one.sids[3])
    for _ in range(3):
        res = await new_process(env, mp)
        if res["walk_done"]:
            break
    named = one.sids[3] in await body_of(env, q1)
    assert await D.stamped(env, one.sids[3]) is not None and not named, ("HW2", res, named)


async def locked_out(env, mp):
    (_one, q1), (two, q2), (_three, _q3) = await in_order(env, 3)
    await D.delete(env, two.sids[3])
    one_a_pass(mp)
    await D.scrub(env)
    tr = env.conn.transaction()
    await tr.start()
    try:
        await env.conn.execute("SELECT 1 FROM match_report_quarantine WHERE id = $1 FOR UPDATE", uuid.UUID(q2))
        skipped = (await D.scrub(env))["skipped"]
    finally:
        await tr.rollback()
    await D.scrub(env)
    end = await D.scrub(env)
    assert (skipped, end["walk_done"], end["closed"]) == (1, True, 0), ("the walk that met the lock", skipped, end)
    assert await places(env) == {q1}, ("HW3", await places(env))
    for _ in range(3):
        end = await D.scrub(env)
    assert end["walk_done"] and end["closed"] == 1 and two.sids[3] not in await body_of(env, q2), ("HW3", end)


async def judged_once(env, mp):
    (one, q1), (two, q2) = await in_order(env, 2)
    built, real = [], main._qscrub_form
    mp.setattr(main, "_qscrub_form", lambda mode, payload, *rest: built.append(payload) or real(mode, payload, *rest))
    await D.delete(env, two.sids[3])
    before = await D.whole(env, q1)
    assert (await D.scrub(env))["walk_rows"] == 1 and len(built) == 2, ("the first walk judges both", len(built))
    assert await D.whole(env, q1) == before, ("the first walk leaves the other report", q1)
    del built[:]
    own = await body_of(env, q1)
    await env.conn.execute("INSERT INTO deleted_steam_ids (steam_id_hash) VALUES ('a deletion that no report names')")
    end = await D.scrub(env)
    assert end["closed"] == 1 and own not in built, ("HW4", end, len(built))
    await D.delete(env, one.sids[3])
    end = await D.scrub(env)
    assert end["closed"] == 1 and one.sids[3] not in await body_of(env, q1), ("HW5", end)


SCENES = {"restarted": restarted, "begun_anew": begun_anew, "locked_out": locked_out, "judged_once": judged_once}

KEEPS = "                if w[\"clean\"]:\n                    await db.execute(text(_QSCRUB_SQL_PLACE)"

MUTANTS = {
    "place-not-kept": (restarted, "HW1", PASS, KEEPS, KEEPS.replace("w[\"clean\"]", "False")),
    "place-not-read": (restarted, "HW1", PASS, "str(min(places)) if places and None not in places else None", "None"),
    "new-deletion-overlooked": (begun_anew, "HW2", PASS, "places = [r[\"held_walked_to\"] for r in owed]",
                                "places = [r[\"held_walked_to\"] for r in owed if r[\"held_walked_to\"]]"),
    "place-past-a-lock": (locked_out, "HW3", PASS, KEEPS, KEEPS.replace("w[\"clean\"]", "True")),
    "hash-not-asked": (judged_once, "HW4", PASS, "if r[\"scrub_seen\"] == mark:", "if False:"),
    "hash-not-kept": (judged_once, "HW4", PASS, "                if seen:\n", "                if False:\n"),
    "deletions-not-in-the-hash": (judged_once, "HW5", "_qscrub_seen", "for i in ids if", "for i in ids if False and"),
    "every-deletion-in-the-hash": (judged_once, "HW4", "_qscrub_seen",
                                   "sorted(i for i in ids if _qscrub_holds(i, toks))", "sorted(hits)"),
}


@pytest.mark.parametrize("scene", sorted(SCENES))
def test_the_walk_keeps_its_place_and_its_judgement(monkeypatch, scene):
    D.run_env(monkeypatch, lambda env: SCENES[scene](env, monkeypatch))


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_each_rule_is_seen(monkeypatch, name):
    scene, tag, fn, old, new = MUTANTS[name]

    async def body(env):
        mutant(monkeypatch, main, fn, [(old, new)])
        await scene(env, monkeypatch)
    with red(tag):
        D.run_env(monkeypatch, body)


def test_the_hash_moves_with_everything_the_form_is_built_from(monkeypatch):
    row, own, other = ({"mode": "ffa", "payload": "{}", "review_note": None, "photon_room_id": "r", "scrub_record": None},
                       "76561190000000001", "76561190000000002")
    base = main._qscrub_seen(row, {own}, set())
    assert base == main._qscrub_seen(dict(row, scrub_seen="x"), {own}, {other}), "the mark itself, another report's deletion"
    for part in row:
        assert main._qscrub_seen(dict(row, **{part: "changed"}), {own}, set()) != base, part
    assert main._qscrub_seen(row, {own}, {own}) != base, "its own deletion"
    assert main._qscrub_seen(row, {"x" + own}, {own}) != main._qscrub_seen(row, {"x" + own}, set()), "a value that holds the id"
    monkeypatch.setattr(main, "_QSCRUB_SEEN_V", main._QSCRUB_SEEN_V + 1)
    assert main._qscrub_seen(row, {own}, set()) != base, "the rules' number"
