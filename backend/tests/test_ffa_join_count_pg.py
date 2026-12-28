"""The count in the answer of an FFA queue join, against PostgreSQL.

A search whose client has been silent for 75 seconds is not counted by the
poll, and since the poll no longer sweeps such rows they stand until the
janitor's next pass. The join's answer counts by the same rule. Needs
CF_TEST_PG_DSN, as test_ffa_poll_cleanup_pg does. All ids are invented.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))

import cf_asm  # noqa: E402
import main  # noqa: E402
import test_ffa_poll_cleanup_pg as fpc  # noqa: E402
import test_qclose1_pg as q  # noqa: E402


async def join(env, sid):
    token = main._current_mod_version.set("1.41.0")
    try:
        req = main._FfaQueueJoinReq(steam_id=sid, display_name="join", region="eu")

        async def go():
            async with env.sm() as db:
                return await main.ffa_queue_join(req, cf_asm.FakeRequest(), db=db)
        return await env._call(go)
    finally:
        main._current_mod_version.reset(token)


def test_a_join_counts_the_searches_the_poll_counts(monkeypatch):
    async def body(env):
        env.mp.setattr(main, "_ffa_gather_last_join_mono", main._ffa_gather_last_join_mono)
        for ago in (1, 60, 90):                   # the third is silent for too long
            await fpc.searcher(env, polled_s=ago)
        ((_pid, sid),) = await q.people(env, 1, "joiner")
        a = await join(env, sid)
        assert a.status == 200 and a["status"] == "ok", a
        assert await env.conn.fetchval("SELECT count(*) FROM ffa_queue WHERE status = 'searching'") == 4
        assert a["queue_count"] == 3, a           # two others and himself
        assert (await fpc.poll_as(env, sid))["queue_count"] == 3
    q.run(monkeypatch, body)
