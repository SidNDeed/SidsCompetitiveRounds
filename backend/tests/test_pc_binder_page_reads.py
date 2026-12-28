"""A binder page reads the drawing data of its own prints, not of the binder.

Every page of a binder read the whole print, its subject's row, ban and worn
name styles for each live print of the owner, sorted them and cut the ten: a
binder of a thousand prints paid for a thousand on each page. The ids and the
order are read for all now, the data for the page.

DISCORD_COLLECTION_TEST_PG_DSN as in test_discord_collection_server.py, whose
helpers these rows use.
"""
import json

import discord_collection_harness as H
from pc_pictures_kit import mutant
from test_discord_collection_server import live, owner_with

BY_IDS = '"WHERE pr.id = ANY(ARRAY(SELECT page.print_id FROM page))"'


def _whole(main):
    """The statement as it was: every live print whole, then the page of them."""
    now = main._pc_binder_page_sql()
    head, rest = now.split("meta AS (", 1)
    middle, tail = rest.split(", drawn AS (", 1)
    final = tail[tail.index("SELECT m.*, p.*"):]
    assert final.count("LEFT JOIN drawn p") == 1 and head.startswith("WITH live AS MATERIALIZED ( ")
    whole = main._pc_composite_row_sql(
        "WHERE pr.owner_player_id = CAST(:owner AS uuid) AND pr.discarded_at IS NULL")
    return ("WITH live AS MATERIALIZED ( " + whole + " ), meta AS (" + middle + " "
            + final.replace("LEFT JOIN drawn p", "LEFT JOIN page p"))


def _binds(main, owner, page):
    binds = {"owner": owner.id, "rall": list(main._pc.RARITIES), "limit": 10, "offset": (page - 1) * 10}
    binds.update({"r" + str(i): r for i, r in enumerate(main._pc.RARITIES)})
    return binds


async def _binder(env):
    """22 live prints of one owner over ten subjects, three discarded."""
    subs = await H.pool(env, 10)
    await env.snapshot()
    owner, kept = await owner_with(env, subs, 5, 3)
    assert len(kept) == 22
    return owner, kept


def _style_reads(plan):
    """How often the worn styles of a print's subject were put together: the
    one aggregate of the statement that stands in a select list."""
    found, todo = [], [plan]
    while todo:
        node = todo.pop()
        todo.extend(node.get("Plans") or [])
        if node["Node Type"] == "Aggregate" and node.get("Parent Relationship") == "SubPlan":
            found.append(node["Actual Loops"])
    assert len(found) == 1, ("PLAN", found, json.dumps(plan)[:600])
    return found[0]


async def _reads(env, sql, owner, page=1):
    rows = await env.rows("EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF, FORMAT JSON) " + sql,
                          _binds(env.main, owner, page))
    plan = rows[0]["QUERY PLAN"]
    return _style_reads((json.loads(plan) if isinstance(plan, str) else plan)[0]["Plan"])


def test_a_page_reads_the_drawing_data_of_its_ten_prints(monkeypatch, tmp_path):
    """Ten of 22, and two on the last page. The statement as it was reads all
    22 for each page: the count this test is about, and its mutant."""
    async def body(env):
        owner, _kept = await _binder(env)
        main = env.main
        got = [await _reads(env, main._pc_binder_page_sql(), owner, page) for page in (1, 3)]
        assert got == [10, 2], ("A8-READS", got)
        assert await _reads(env, _whole(main), owner) == 22, "the old statement"
        every = mutant(main._pc_binder_page_sql, BY_IDS,
                       '"WHERE pr.id = ANY(ARRAY(SELECT live.print_id FROM live))"')
        assert await _reads(env, every(), owner) == 22, "MUTANT"
    live(monkeypatch, tmp_path, body)


def test_every_page_is_the_page_it_was(monkeypatch, tmp_path):
    """The same rows in the same order with the same columns and counts as the
    whole statement gives, page by page and past the end; and through the route
    the ten prints of a page with the binder's count beside them."""
    async def body(env):
        owner, kept = await _binder(env)
        main = env.main
        seen = []
        for page in (1, 2, 3, 4):
            binds = _binds(main, owner, page)
            now = await env.rows(main._pc_binder_page_sql(), binds)
            was = await env.rows(_whole(main), binds)
            assert [list(r) for r in now] == [list(r) for r in was], ("COLUMNS", page)
            assert now == was, ("A8-SAME", page)
            assert now[0]["live_total"] == 22, ("COUNT", page, now[0]["live_total"])
            seen += [str(r["print_id"]) for r in now if r["print_id"] is not None]
        assert sorted(seen) == sorted(p["print_id"] for p in kept), "ALL-ONCE"
        r = await env.binder_json(owner.discord, owner.discord, page=2)
        assert r.status_code == 200, r.text[:300]
        body_ = r.json()
        assert [p["print_id"] for p in body_["prints"]] == seen[10:20] and body_["count"] == 22
    live(monkeypatch, tmp_path, body)
