"""A stake that stays open alone is seen, once, against PostgreSQL.

test_refund_uncovered_stake_pg leaves one wager open on an ended lobby or
series: its bettor's gold_spent does not cover the stake. The sweep of such
wagers comes every minute, and _say_open_stakes, called behind it, puts one
post into the staff's outbox and one line into the log for that wager. The
outbox row is the memory: three passes say it once, and once the balance is
right the stake goes back and nothing is said again. The post names the wager
and its amount, and stands in the staff's channel only. The refund passes that
move nothing print no line of their own. As long as the stake is open
_open_stakes lists it, whatever the channel has scrolled away.

A mutant is main._say_open_stakes or main._open_stakes with one text changed,
put in its place in main. Needs CF_TEST_PG_DSN, as test_qclose1_pg does. All
ids are invented.
"""

import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))

import main  # noqa: E402
import test_qclose1_pg as q  # noqa: E402
import test_refund_uncovered_stake_pg as rus  # noqa: E402

MARK = "[STAKE-OPEN]"
SHOWN = {"ffa": "FFA", "team": "2v2"}


async def rows(env):
    """Every post of an open stake, whatever channel it is for."""
    return [(r["channel_id"], r["content"]) for r in await env.conn.fetch(
        "SELECT channel_id, content FROM pending_channel_posts WHERE strpos(content, $1) > 0 ORDER BY id",
        MARK)]


async def posts(env):
    got = await rows(env)
    assert {ch for ch, _ in got} <= {main.MAIL_ADMIN_CHANNEL_ID}, "a stake is named outside the staff's channel"
    return [content for _, content in got]


def said(env):
    return [ln for ln in env.lines if MARK in ln]


async def listed(env):
    """What _open_stakes answers: (mode, wager id, amount), oldest post first."""
    async def go():
        async with env.sm() as db:
            return await main._open_stakes(db)
    got = (await env._call(go)).body
    assert all(set(r) == {"mode", "wager", "amount", "since"} and r["since"] is not None for r in got), got
    return [(r["mode"], r["wager"], r["amount"]) for r in got]


def test_the_channel_is_the_one_the_bot_calls_the_staffs():
    """main and the bot each write the staff's channel down; a stake goes to
    that one, so the two must be the same."""
    with open(os.path.join(HERE, "..", "discord_bot.py"), encoding="utf-8") as fh:
        assert 'os.getenv("ADMIN_CHANNEL", "%s")' % main.MAIL_ADMIN_CHANNEL_ID in fh.read()


async def one_open(env, kind):
    """A closed group with two wagers, ten minutes old and more, one of them
    not covered: (group id, the short bettor, the other one, the short wager's id)."""
    k = rus.KINDS[kind]
    gid, (poor, other) = await k.make(env)
    await rus.set_spent(env, poor, 60)
    await q.tick(env, getattr(main, k.loop))
    assert await rus.status(env, k, gid) == k.closed
    assert await rus.stake(env, k, gid, other) == rus.BACK
    assert await rus.stake(env, k, gid, poor) == rus.SHORT
    assert await posts(env) == [], "said before the sweep looked at the group"
    await env.conn.execute(
        "UPDATE %s SET created_at = clock_timestamp() - interval '11 minutes' WHERE %s = $1"
        % (k.bets, k.key), gid)
    bid = await env.conn.fetchval(
        "SELECT id FROM %s WHERE %s = $1 AND player_id = $2" % (k.bets, k.key), gid, poor)
    return gid, poor, other, bid


async def three_passes(env):
    for _ in range(3):
        await q.tick(env, main.queue_cleanup_loop)


@pytest.mark.parametrize("kind", sorted(rus.KINDS))
def test_the_open_stake_is_said_once_and_not_after_it_went_back(monkeypatch, kind):
    k = rus.KINDS[kind]

    async def body(env):
        gid, poor, other, bid = await one_open(env, kind)
        at = len(env.lines)
        await three_passes(env)
        assert await rus.stake(env, k, gid, poor) == rus.SHORT
        assert await rus.stake(env, k, gid, other) == rus.BACK
        (post,) = await posts(env)
        assert post.startswith("%s %s wager %s stays open, 100 gold: " % (MARK, SHOWN[kind], bid)), post
        assert said(env) == [post], said(env)
        assert await listed(env) == [(SHOWN[kind], str(bid), 100)]
        for pid in (poor, other):
            sid, name = await env.conn.fetchrow(
                "SELECT steam_id, display_name FROM players WHERE id = $1", pid)
            assert not [x for x in (str(pid), sid, name) if x in post], "the post names a player"
        assert not [ln for ln in env.lines[at:] if "refunded 0 of" in ln or "0 settled, 0 refunded" in ln]
        await rus.set_spent(env, poor, 100)           # the balance is put right by hand
        assert await listed(env) == [(SHOWN[kind], str(bid), 100)], "open until it went back"
        for _ in range(2):
            await q.tick(env, main.queue_cleanup_loop)
            assert await rus.stake(env, k, gid, poor) == rus.BACK
            assert await listed(env) == []
        assert await posts(env) == [post] and said(env) == [post]
    q.run(monkeypatch, body)


async def sc_the_sweep_says(env, sweep=None):
    """A void 1v1 series, as a ban leaves it, whose one bettor is 40 gold short. Three passes of
    the stale-series sweep say the stake once; once the balance is right it goes back."""
    env.mp.setattr(main, "IS_REPLICA", False)
    gid = await q.ranked_with_bet(env, age_s=7200)
    bid, bettor = await env.conn.fetchrow("SELECT id, player_id FROM bets WHERE series_id = $1", gid)
    await env.conn.execute(
        "UPDATE ranked_series SET status = 'abandoned', invalidated_at = clock_timestamp(),"
        " invalidation_reason = 'member_banned' WHERE id = $1", gid)
    await rus.set_spent(env, bettor, 60)
    for _ in range(3):
        await q._prune(env, sweep)
    got = await posts(env)
    assert [p.split(", ")[0] for p in got] == ["%s 1v1 wager %s stays open" % (MARK, bid)], (
        "the sweep said another number of posts than one", got)
    assert "did not wait" not in got[0] and " Other stakes on that series can wait with it. Once " in got[0], got
    assert await listed(env) == [("1v1", str(bid), 100)]
    await rus.set_spent(env, bettor, 100)
    for _ in range(2):
        await q._prune(env, sweep)
        assert await env.conn.fetchval("SELECT settlement_kind FROM bets WHERE id = $1", bid) == "refunded"
        assert await listed(env) == []
    assert await posts(env) == got


def test_the_sweep_says_a_1v1_stake_that_it_could_not_give_back(monkeypatch):
    q.run(monkeypatch, sc_the_sweep_says)


def test_mutant_a_sweep_that_says_no_open_stake_is_red(monkeypatch):
    async def body(env):
        silent = q.mutant(main._prune_stale_series, "ranked_ids=_short)", "ranked_ids=())")
        with pytest.raises(AssertionError, match="another number of posts than one"):
            await sc_the_sweep_says(env, silent)
    q.run(monkeypatch, body)


def test_a_1v1_stake_is_said_in_the_same_list(monkeypatch):
    """The function by itself, called by hand: two wagers on one series, one not covered, no
    refund run here. The short one is said once over three calls, the covered one never; a
    call without a group says nothing."""
    async def body(env):
        gid = await q.ranked_with_bet(env, age_s=7200)         # a bettor whose 100 are covered
        poor = await q.ranked_with_bet(env, age_s=7200)
        bettor = await env.conn.fetchval("SELECT player_id FROM bets WHERE series_id = $1", poor)
        await env.conn.execute("UPDATE bets SET series_id = $1 WHERE series_id = $2", gid, poor)
        await rus.set_spent(env, bettor, 60)
        bid = await env.conn.fetchval("SELECT id FROM bets WHERE player_id = $1", bettor)

        async def say(ids):
            async def go():
                async with env.sm() as db:
                    await main._say_open_stakes(db, (), (), ranked_ids=ids)
            await env._call(go)
        await say([])
        assert await posts(env) == []
        for _ in range(3):
            await say([gid])
        (post,) = await posts(env)
        assert post.startswith("%s 1v1 wager %s stays open, 100 gold: " % (MARK, bid)), post
        assert said(env) == [post], said(env)
        assert await listed(env) == [("1v1", str(bid), 100)]
        await env.conn.execute(
            "UPDATE bets SET settled_at = clock_timestamp(), payout = amount, settlement_kind = 'refunded'"
            " WHERE id = $1", bid)
        assert await listed(env) == []
    q.run(monkeypatch, body)


@pytest.mark.parametrize("name, old, new, times", [
    ("silent", "if not lobby_ids and not series_ids and not ranked_ids:", "if True:", 0),
    ("every-pass", "WHERE NOT EXISTS (", "WHERE 1 = 1 OR NOT EXISTS (", 3)])
@pytest.mark.parametrize("kind", sorted(rus.KINDS))
def test_mutants_never_said_and_said_every_pass_are_red(monkeypatch, kind, name, old, new, times):
    async def body(env):
        await one_open(env, kind)
        env.mp.setattr(main, "_say_open_stakes", q.mutant(main._say_open_stakes, old, new))
        await three_passes(env)
        got = len(await posts(env)), len(said(env))
        print("RED open-stake", name, kind, got)
        assert got == (times, times), got
    q.run(monkeypatch, body)


def test_mutant_a_post_for_another_channel_is_red(monkeypatch):
    async def body(env):
        await one_open(env, "ffa")
        env.mp.setattr(main, "_say_open_stakes", q.mutant(
            main._say_open_stakes, '{"ch": MAIL_ADMIN_CHANNEL_ID, "ffa"', '{"ch": "1", "ffa"'))
        await three_passes(env)
        ((channel, _post),) = await rows(env)
        print("RED open-stake another-channel", channel)
        assert channel == "1"
        with pytest.raises(AssertionError, match="outside the staff's channel"):
            await posts(env)
        assert await listed(env) == []
    q.run(monkeypatch, body)


@pytest.mark.parametrize("kind", sorted(rus.KINDS))
def test_mutant_a_list_that_keeps_what_went_back_is_red(monkeypatch, kind):
    k = rus.KINDS[kind]

    async def body(env):
        gid, poor, _other, bid = await one_open(env, kind)
        await three_passes(env)
        await rus.set_spent(env, poor, 100)
        await q.tick(env, main.queue_cleanup_loop)
        assert await rus.stake(env, k, gid, poor) == rus.BACK and await listed(env) == []
        at = "FROM %s b WHERE b.settled_at IS NULL" % k.bets
        env.mp.setattr(main, "_open_stakes", q.mutant(main._open_stakes, at, "FROM %s b" % k.bets))
        got = await listed(env)
        print("RED open-stake list", kind, got)
        assert got == [(SHOWN[kind], str(bid), 100)]
    q.run(monkeypatch, body)
