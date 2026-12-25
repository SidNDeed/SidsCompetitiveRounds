"""/chat/recent: one bounded read for each channel (SPEED-SERVER 7b).

The former answer comes from the real handler too: its statement is turned back
into the former one on its way to the server (inv_pg's Env.rewriting), with one
addition, the id behind the time in the last ORDER BY. The former text had the
time alone there, so rows of one moment came in either order; this fixes one.

CF_TEST_PG_DSN names the database; unset, the cases fail."""

import datetime as dt
import json
import os
import re
import sys

from sqlalchemy import event

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import inv_pg  # noqa: E402
import main  # noqa: E402

BASE = dt.datetime(2026, 1, 1, 12, 0, tzinfo=dt.timezone.utc)
READ = re.compile(r"WITH ranked AS \((.*?)\), fair AS \((.*?)\) SELECT cm\.id", re.S)


def _former(with_filter):
    """The former read, on the binds of the new one."""
    def put(m):
        chans = re.findall(r"cm\.channel = (\$\d+)", m.group(1))
        limit = re.search(r"LIMIT (\$\d+)", m.group(2)).group(1)
        assert chans, m.group(0)
        if with_filter:
            cond = "AND cm.channel = ANY(ARRAY[%s]) " % ", ".join("CAST(%s AS text)" % c for c in chans)
        else:       # no channel asked for: no filter; the binds are only named
            cond = "".join("AND CAST(%s AS text) IS NOT NULL " % c for c in chans)
        return ("WITH ranked AS ("
                "  SELECT cm.id, cm.source, cm.steam_id, cm.discord_id, cm.display_name,"
                "         cm.message, cm.created_at, cm.channel,"
                "         ROW_NUMBER() OVER (PARTITION BY cm.channel"
                "                            ORDER BY cm.created_at DESC, cm.id DESC) AS rn"
                "    FROM chat_messages cm"
                "   WHERE cm.deleted_at IS NULL " + cond +
                "), fair AS ("
                "  SELECT * FROM ranked WHERE rn <= " + limit +
                "   ORDER BY rn, created_at DESC, id DESC LIMIT " + limit +
                ") SELECT cm.id")
    return put


async def _fill(env):
    """Row g of a channel is g seconds old and reads "<channel> g". es has no
    row. The newest row of ru and the seven newest of global are deleted;
    global's rows 10 and 11 are of one moment, and so are uk's 1 and 2."""
    for start, channel, first, last, deleted, twin in (
            (0, "global", 1, 5000, 7, 11), (10000, "ru", 0, 3, 0, None),
            (20000, "uk", 1, 250, -1, 2), (30000, "sv", 1, 1, -1, None)):
        await env.conn.execute(
            "INSERT INTO chat_messages (id, source, display_name, message, channel, created_at, deleted_at)"
            " SELECT $1::bigint + g, 'ingame', 'name', $2::text || ' ' || g, $2::text,"
            "        $3::timestamptz - make_interval(secs => CASE WHEN g = $7::int THEN g - 1 ELSE g END),"
            "        CASE WHEN g <= $6::int THEN $3::timestamptz END"
            "   FROM generate_series($4::int, $5::int) AS g",
            start, channel, BASE, first, last, deleted, twin)
    await env.conn.execute("ANALYZE chat_messages")


def _ask(channels, limit):
    return lambda db: main.get_recent_chat(limit=limit, channels=channels, db=db)


def _texts(ans):
    return [m["message"] for m in ans["messages"]]


# (channels, limit, rows in the answer)
ASKED = [("", 50, 50), ("", 200, 200), ("global", 50, 50), ("global", 200, 200), ("ru", 50, 3), ("es", 50, 0),
         ("sv", 1, 1), ("uk", 200, 200), ("uk,global", 50, 50), ("es,ru", 50, 3), ("global,ru,es,uk,sv", 7, 7),
         ("ru,ru", 50, 3), ("global,uk,global", 9, 9), ("GLOBAL", 3, 3), ("ru,xx", 50, 3), ("xx", 50, 50)]


def test_the_answer_is_the_former_one_for_every_way_to_ask(monkeypatch):
    async def body(env):
        await _fill(env)
        for channels, limit, count in ASKED:
            filtered = channels not in ("", "xx")
            with env.rewriting(READ, _former(filtered)) as hits:
                before = await env.ok(_ask(channels, limit))
            assert len(hits) == 1, (channels, hits)
            after = await env.ok(_ask(channels, limit))
            assert len(_texts(after)) == count, (channels, limit, _texts(after))
            assert after == before, (channels, limit, _texts(before), _texts(after))
    inv_pg.case(monkeypatch, body, prefix="chat")


def test_the_rows_themselves(monkeypatch):
    """Oldest first, no deleted row, the higher id newer in one moment, and
    each channel's newest row before any channel's second."""
    async def body(env):
        await _fill(env)
        assert _texts(await env.ok(_ask("ru", 50))) == ["ru 3", "ru 2", "ru 1"]
        assert _texts(await env.ok(_ask("global", 3))) == ["global 11", "global 9", "global 8"]
        assert _texts(await env.ok(_ask("global", 4))) == ["global 10", "global 11", "global 9", "global 8"]
        assert _texts(await env.ok(_ask("uk", 1))) == ["uk 2"]
        seven = _texts(await env.ok(_ask("global,ru,es,uk,sv", 7)))
        assert set(seven) == {"global 8", "ru 1", "uk 2", "sv 1", "global 9", "ru 2", "uk 1"}
    inv_pg.case(monkeypatch, body, prefix="chat")


def test_an_empty_table_answers_an_empty_list(monkeypatch):
    """control."""
    async def body(env):
        assert (await env.ok(_ask("", 50))).body == {"messages": []}
    inv_pg.case(monkeypatch, body, prefix="chat")


def test_the_read_stops_near_the_limit_in_the_longest_channel(monkeypatch):
    """The rows that the scans of chat_messages hand on: the former read takes
    all 4,993 standing rows of global for an answer of 50."""
    async def body(env):
        await _fill(env)

        async def rows_read():
            got = []

            def rec(conn, cursor, statement, parameters, context, executemany):
                if "WITH ranked AS (" in statement:
                    got.append((statement, tuple(parameters)))
            event.listen(env.engine.sync_engine, "before_cursor_execute", rec)
            try:
                await env.ok(_ask("global", 50))
            finally:
                event.remove(env.engine.sync_engine, "before_cursor_execute", rec)
            assert len(got) == 1, got
            await env.conn.execute("SET enable_seqscan = off")
            await env.conn.execute("SET enable_bitmapscan = off")
            try:
                out = json.loads(await env.conn.fetchval(
                    "EXPLAIN (ANALYZE, FORMAT JSON) " + got[0][0], *got[0][1]))
            finally:
                await env.conn.execute("RESET enable_seqscan")
                await env.conn.execute("RESET enable_bitmapscan")
            todo, rows, names = [out[0]["Plan"]], 0, set()
            while todo:
                node = todo.pop()
                todo.extend(node.get("Plans", ()))
                if node.get("Relation Name") == "chat_messages":
                    rows += node["Actual Rows"] * node["Actual Loops"]
                    names.add(node.get("Index Name"))
            return rows, names

        with env.rewriting(READ, _former(True)) as hits:
            before, _ = await rows_read()
        assert len(hits) == 1, hits
        assert before == 4993, before
        after, names = await rows_read()
        assert 50 <= after < 150, after     # the sort by id inside a moment reads a little beyond the limit
        # V2: either index gives the order by time (019 makes the second); a walk of the table has no index name.
        assert names and names <= {"ix_chat_messages_channel_created", "idx_chat_messages_created"}, names
    inv_pg.case(monkeypatch, body, prefix="chat")
