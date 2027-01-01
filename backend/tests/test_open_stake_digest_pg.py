"""The held reports' digest feed names how many stakes are still open.

totals.open_stakes of the feed's first page is the length of _open_stakes: 1
while the one wager of test_open_stake_seen_pg waits, 0 before it was said and
again once it went back. When it cannot be counted the feed answers as before
and says None. What the bot makes of the number is in test_qdig_bot. Needs
CF_TEST_PG_DSN, as test_qclose1_pg does. All ids are invented.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))

import main  # noqa: E402
import test_open_stake_seen_pg as oss  # noqa: E402
import test_qclose1_pg as q  # noqa: E402
import test_refund_uncovered_stake_pg as rus  # noqa: E402

KEY = "internal"


async def totals(env):
    env.mp.setenv("API_SECRET_KEY", KEY)

    async def go():
        async with env.sm() as db:
            return await main.internal_quarantine_digest(hw=None, after_at=None, after_id=None,
                                                         x_internal_key=KEY, db=db)
    a = await env._call(go)
    assert a.status == 200 and a["rows"] == [] and a["totals"]["pending"] == 0, a
    return a["totals"]


def test_the_feed_counts_the_stake_while_it_is_open(monkeypatch):
    async def body(env):
        _gid, poor, _other, _bid = await oss.one_open(env, "team")
        got = [(await totals(env))["open_stakes"]]
        await oss.three_passes(env)
        got.append((await totals(env))["open_stakes"])
        await rus.set_spent(env, poor, 100)
        await q.tick(env, main.queue_cleanup_loop)
        got.append((await totals(env))["open_stakes"])
        assert got == [0, 1, 0], got
    q.run(monkeypatch, body)


def test_a_count_that_fails_does_not_cost_the_reports_their_feed(monkeypatch):
    async def body(env):
        async def broken(db):
            await db.execute(main.text("SELECT 1 / 0"))
        env.mp.setattr(main, "_open_stakes", broken)
        assert (await totals(env))["open_stakes"] is None
        assert any(ln.startswith("[STAKE-OPEN] not counted for the digest") for ln in env.lines), env.lines
    q.run(monkeypatch, body)
