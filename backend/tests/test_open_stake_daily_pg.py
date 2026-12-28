"""A stake that stays open is said once a day, also while no report is held.

test_open_stake_seen_pg: a wager that cannot go back gets one post of its own.
The held reports' daily reminder says how many stakes are open, but it is due
only while a held report needs a decision. _remind_open_stakes, called behind
_say_open_stakes in the minute pass, puts one line a day into the staff's outbox
on the other days. The created_at of that line is its stamp, so the cases move
the posts back in time instead of waiting.

A mutant is main._remind_open_stakes with one text changed, put in its place in
main. Needs CF_TEST_PG_DSN, as test_qclose1_pg does. All ids are invented.
"""

import os
import sys
from datetime import datetime, timedelta, timezone

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))

import main  # noqa: E402
import test_open_stake_seen_pg as oss  # noqa: E402
import test_qclose1_pg as q  # noqa: E402
import test_refund_uncovered_stake_pg as rus  # noqa: E402

DAILY = oss.MARK + " Still open, "


async def hours_pass(env, hours):
    """Every post becomes `hours` older."""
    await env.conn.execute(
        "UPDATE pending_channel_posts SET created_at = created_at - make_interval(hours => $1)", hours)


async def a_held_report_was_reminded(env, hours_ago):
    """A held report, decided since, whose last reminder went out `hours_ago`."""
    await env.conn.execute(
        "INSERT INTO match_report_quarantine"
        " (mode, reason, http_status, payload, status, reviewed_at, digest_reminded_at)"
        " VALUES ('team', 'series_completed', 400, '{}'::jsonb, 'discarded', now(),"
        "         now() - make_interval(hours => $1))", hours_ago)


async def remind(env):
    async def go():
        async with env.sm() as db:
            await main._remind_open_stakes(db)
            return (await db.execute(main.text("SELECT 7"))).scalar()
    assert (await env._call(go)).body == 7, "the session is of no use any more"


@pytest.mark.parametrize("kind", sorted(rus.KINDS))
def test_an_open_stake_is_said_once_a_day_while_no_report_is_held(monkeypatch, kind):
    k = rus.KINDS[kind]

    async def body(env):
        gid, poor, other, bid = await oss.one_open(env, kind)
        await oss.three_passes(env)
        (first,) = await oss.posts(env)
        assert await env.conn.fetchval("SELECT count(*) FROM match_report_quarantine") == 0
        await hours_pass(env, 23)
        await oss.three_passes(env)
        assert await oss.posts(env) == [first], "said again within the day"
        await hours_pass(env, 2)
        await oss.three_passes(env)
        _first, second = await oss.posts(env)
        assert second.startswith("%s1 stake: %s wager %s, 100 gold. " % (DAILY, oss.SHOWN[kind], bid)), second
        for pid in (poor, other):
            sid, name = await env.conn.fetchrow("SELECT steam_id, display_name FROM players WHERE id = $1", pid)
            assert not [x for x in (str(pid), sid, name) if x in second], "the line names a player"
        assert await oss.listed(env) == [(oss.SHOWN[kind], str(bid), 100)], "the line is no wager's own post"
        await hours_pass(env, 25)
        await oss.three_passes(env)
        assert await oss.posts(env) == [first, second, second] == oss.said(env)
        await hours_pass(env, 25)
        await rus.set_spent(env, poor, 100)           # the balance is put right by hand
        await oss.three_passes(env)
        assert await rus.stake(env, k, gid, poor) == rus.BACK
        assert await oss.posts(env) == [first, second, second] == oss.said(env), "said after it went back"
    q.run(monkeypatch, body)


def test_a_day_on_which_the_held_reports_reminder_went_out_has_no_second_line(monkeypatch):
    """That reminder names the open stakes itself. It is due after the same 24
    hours, so it has one hour more to go first; on the day after the last one
    the stakes' own line is back."""
    async def body(env):
        await oss.one_open(env, "team")
        await oss.three_passes(env)
        await a_held_report_was_reminded(env, 24)
        await hours_pass(env, 30)
        await oss.three_passes(env)
        assert len(await oss.posts(env)) == 1, "said beside the held reports' reminder"
        await env.conn.execute(
            "UPDATE match_report_quarantine SET digest_reminded_at = digest_reminded_at - interval '2 hours'")
        await oss.three_passes(env)
        _first, second = await oss.posts(env)
        assert second.startswith(DAILY), second
    q.run(monkeypatch, body)


def the_list(env, hours):
    """_open_stakes answers one wager for each of `hours`, said that long ago."""
    async def rows(db):
        now = datetime.now(timezone.utc)
        return [{"mode": "2v2", "wager": "0bad0bad-0000-4000-8000-%012d" % n, "amount": 100000,
                 "since": now - timedelta(hours=h)} for n, h in enumerate(hours)]
    env.mp.setattr(main, "_open_stakes", rows)


def test_a_long_list_stays_one_message(monkeypatch):
    async def body(env):
        the_list(env, [25] * 12)
        await remind(env)
        (line,) = await oss.posts(env)
        assert line.startswith(DAILY + "12 stakes: ") and "; and 2 more. " in line, line
        assert line.count(" wager ") == 10 and len(line) < 2000, len(line)
    q.run(monkeypatch, body)


def test_a_new_stake_does_not_put_off_the_line_of_an_older_one(monkeypatch):
    async def body(env):
        await env.conn.execute(
            "INSERT INTO pending_channel_posts (channel_id, content) VALUES ($1, $2)", main.MAIL_ADMIN_CHANNEL_ID,
            oss.MARK + " 2v2 wager 0bad0bad-0000-4000-8000-000000000001 stays open, 100000 gold: said just now")
        the_list(env, [0])
        await remind(env)
        assert len(await oss.posts(env)) == 1, "a stake is named again on the day of its own post"
        the_list(env, [25, 0])
        for _ in range(2):
            await remind(env)
            _own, line = await oss.posts(env)
            assert line.startswith(DAILY + "2 stakes: "), line
    q.run(monkeypatch, body)


def test_a_list_that_cannot_be_read_ends_nothing(monkeypatch):
    async def body(env):
        async def broken(db):
            await db.execute(main.text("SELECT 1 / 0"))
        env.mp.setattr(main, "_open_stakes", broken)
        await remind(env)
        assert await oss.posts(env) == []
        assert any(ln.startswith(oss.MARK + " daily line not said") for ln in env.lines), env.lines
    q.run(monkeypatch, body)


# name: (the text, what stands there instead, the posts after a day without and
# after a day with a held reports' reminder). The product: 2 and 1.
MUTANTS = {
    "never": ("if stakes:", "if False:", (1, 1)),
    "every-pass": ("c.created_at > NOW()", "FALSE AND c.created_at > NOW()", (4, 1)),
    "beside-the-held-reports": ("h.digest_reminded_at > NOW()", "FALSE AND h.digest_reminded_at > NOW()", (2, 2)),
}


@pytest.mark.parametrize("name", ["", *sorted(MUTANTS)])
def test_mutants_never_said_said_every_pass_and_said_twice_are_red(monkeypatch, name):
    old, new, want = MUTANTS.get(name, (None, None, (2, 1)))

    async def body(env):
        if name:
            env.mp.setattr(main, "_remind_open_stakes", q.mutant(main._remind_open_stakes, old, new))
        await oss.one_open(env, "ffa")
        await oss.three_passes(env)
        (first,) = [p for p in await oss.posts(env) if not p.startswith(DAILY)]
        await env.conn.execute("DELETE FROM pending_channel_posts WHERE content <> $1", first)
        got = []
        for held in (False, True):
            await env.conn.execute("DELETE FROM pending_channel_posts WHERE content <> $1", first)
            if held:
                await a_held_report_was_reminded(env, 1)
            await hours_pass(env, 25)
            await oss.three_passes(env)
            got.append(len(await oss.posts(env)))
        print("open-stake daily", name or "product", got)
        assert tuple(got) == want, got
    q.run(monkeypatch, body)
