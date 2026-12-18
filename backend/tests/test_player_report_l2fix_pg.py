"""Ask 14 (the player report form), landing 2's cold round on the server part,
on PostgreSQL: what the routes do, for the report-route rows it required. The
case schema, the test app and the seeding are test_player_reports_pg.py's.

  R9   rule 9 counts the reporter's filings of the last 24 hours (one filing
       for each accepted report: the reporter and the time, nothing of the
       report). The deletion of a reported account removes the report and
       leaves its filing, so the reporter's count does not drop. The count
       and the filing's insert are one step per reporter: both run under the
       reporter's identity lock (main._identity_lock_many), in the
       transaction that commits the report. Account deletion removes the
       deleted account's own filings by its own statement, and a submit
       deletes its reporter's filings once they are past twice the window.
  R14  the admin log download's log line carries the admin's account id
       shortened as the bot's _discord_tail shortens an id, never whole.

The claims over the sources are test_player_report_l2fix.py's.
"""
import asyncio
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))
sys.path.insert(0, HERE)

import main  # noqa: E402
import player_report_rules as rules  # noqa: E402
from test_player_reports_pg import (DAY, HOUR, LOG, MINUTE, code, held_identity, lock_waiters,  # noqa: E402
                                    run_env, seed_game, writes)

FILINGS = "SELECT count(*) FROM player_report_filings WHERE reporter_id = $1"


async def filings(env, p):
    """Every filing of that account, whatever its age."""
    return await env.conn.fetchval(FILINGS, p.pid)


async def remaining(env, token):
    r = await env.games(token)
    assert r.status_code == 200, r.text
    return r.json()["remaining"]


# -- R9: the day's limit is counted from the filings ------------------------------------

def test_r9_a_deleted_reported_account_leaves_the_reporters_day_count_as_it_was(monkeypatch):
    async def body(env):
        me, *others = await env.players(7)
        token = await env.session(me.steam)
        games = [await seed_game(env.conn, "1v1", [me.pid, o.pid], ago=(i + 1) * HOUR)
                 for i, o in enumerate(others)]
        assert rules.REPORTS_PER_DAY == 5
        for g, o in zip(games[:5], others[:5]):
            r = await env.submit(token, "1v1", g, o.steam)
            assert r.status_code == 200, r.text
        assert await remaining(env, token) == 0 and await filings(env, me) == 5

        await env.delete_account(others[0])

        # The report naming the deleted account went with it; its filing stays
        # and still counts, so the day's limit is reached as before.
        assert await env.count() == 4
        assert await filings(env, me) == 5
        assert await remaining(env, token) == 0
        before = await env.fingerprint()
        r = await env.submit(token, "1v1", games[5], others[5].steam)
        assert code(r) == (429, "report_limit"), r.text
        # Refused at the first reading: no statement wrote, nothing changed.
        assert writes(env.last) == [], writes(env.last)
        assert await env.fingerprint() == before and await filings(env, me) == 5
        # The control: one filing put past the day frees exactly one place.
        now = await env.conn.fetchval("SELECT now()")
        await env.conn.execute(
            "UPDATE player_report_filings SET filed_at = $2 WHERE id = (SELECT id FROM player_report_filings"
            " WHERE reporter_id = $1 ORDER BY filed_at, id LIMIT 1)", me.pid, now - DAY - MINUTE)
        assert await remaining(env, token) == 1
        r = await env.submit(token, "1v1", games[5], others[5].steam)
        assert r.status_code == 200, r.text
        assert await remaining(env, token) == 0 and await filings(env, me) == 6
    run_env(monkeypatch, body, prefix="plrfile")


def test_r9_two_submits_of_one_reporter_at_a_count_of_four_admit_exactly_one(monkeypatch):
    """The count and the filing's insert are one step per reporter. Two submits
    of one reporter both pass the first, lock-free reading at a count of four
    and queue at the reporter's identity lock; the one that takes it second
    counts five under it and is refused."""
    async def body(env):
        me, *others = await env.players(7)
        token = await env.session(me.steam)
        games = [await seed_game(env.conn, "1v1", [me.pid, o.pid], ago=(i + 1) * HOUR)
                 for i, o in enumerate(others)]
        for g, o in zip(games[:4], others[:4]):
            r = await env.submit(token, "1v1", g, o.steam)
            assert r.status_code == 200, r.text
        assert await remaining(env, token) == 1 and await filings(env, me) == 4
        # Room for both to queue: the lock's budget outlasts the hold below.
        monkeypatch.setattr(main, "FORMATION_LOCK_TIMEOUT_MS", 20000)
        blocker, held = await held_identity(env, me.steam)
        try:
            tasks = [asyncio.ensure_future(env.submit(token, "1v1", games[i], others[i].steam)) for i in (4, 5)]
            waiting = await lock_waiters(env, blocker.get_server_pid(), 2)
            assert len(waiting) == 2, "the two submits did not both reach the identity lock: %r" % (waiting,)
            assert not any(t.done() for t in tasks)
            assert await filings(env, me) == 4 and await env.count() == 4
        finally:
            await held.rollback()
            await blocker.close()
        answers = sorted((code(await t) for t in tasks), key=repr)
        assert answers == [(200, None), (429, "report_limit")], answers
        assert await filings(env, me) == 5 and await env.count() == 5
        assert await remaining(env, token) == 0
    run_env(monkeypatch, body, prefix="plrrace")


def test_r9_account_deletion_removes_the_deleted_accounts_own_filings_and_no_other(monkeypatch):
    async def body(env):
        a, b, c = await env.players(3)
        tokens = {p.steam: await env.session(p.steam) for p in (a, b, c)}
        g = await seed_game(env.conn, "1v2", [a.pid, b.pid, c.pid])
        for who, whom in ((a, b), (b, c), (c, a), (b, a)):
            r = await env.submit(tokens[who.steam], "1v2", g, whom.steam)
            assert r.status_code == 200, r.text
        assert [await filings(env, p) for p in (a, b, c)] == [1, 2, 1]

        await env.delete_account(b)

        # b's own two go by delete_player_data's own statement: the players row
        # is anonymised in place, so no foreign key action removes them. a's
        # filing, whose report named b and went with b, stays and counts for a.
        assert [await filings(env, p) for p in (a, b, c)] == [1, 0, 1]
        assert await env.count() == 1
        assert await remaining(env, tokens[a.steam]) == 4
    run_env(monkeypatch, body, prefix="plrkeep")


def test_r9_a_submit_deletes_its_reporters_filings_past_twice_the_window_and_no_other(monkeypatch):
    """Both sides of the clean-up's bound: a filing 49 hours old is deleted
    by its reporter's next submit; one 30 hours old is neither counted nor
    deleted; another account's filings are not touched."""
    async def body(env):
        me, ann, bo = await env.players(3)
        token = await env.session(me.steam)
        g = await seed_game(env.conn, "1v2", [me.pid, ann.pid, bo.pid])
        now = await env.conn.fetchval("SELECT now()")
        ages = (49 * HOUR, 30 * HOUR, DAY - MINUTE)
        for p in (me, ann):
            for age in ages:
                await env.conn.execute(
                    "INSERT INTO player_report_filings (reporter_id, filed_at) VALUES ($1, $2)", p.pid, now - age)

        async def stamps(p):
            return [x["filed_at"] for x in await env.conn.fetch(
                "SELECT filed_at FROM player_report_filings WHERE reporter_id = $1 ORDER BY filed_at", p.pid)]
        assert await stamps(me) == await stamps(ann) == [now - age for age in ages]
        # Only the filing inside the day counts: not the 30-hour one.
        assert await remaining(env, token) == 4
        r = await env.submit(token, "1v2", g, ann.steam)
        assert r.status_code == 200, r.text
        mine = await stamps(me)
        # The 49-hour filing is gone; the 30-hour one and the day's one stay,
        # with the new filing after them.
        assert mine[:2] == [now - 30 * HOUR, now - (DAY - MINUTE)] and len(mine) == 3 and mine[2] >= now, mine
        assert await stamps(ann) == [now - age for age in ages]
        # The 30-hour filing is still not counted.
        assert await remaining(env, token) == 3
    run_env(monkeypatch, body, prefix="plrprune")


# -- R14: the admin's account id in the log download's line -------------------------------

def test_r14_the_log_download_line_carries_the_admins_id_shortened_never_whole(monkeypatch, capsys):
    async def body(env):
        adm = await env.admin()
        me, ann = await env.players(2)
        token = await env.session(me.steam)
        g = await seed_game(env.conn, "1v1", [me.pid, ann.pid])
        r = await env.submit(token, "1v1", g, ann.steam, log_text=LOG)
        assert r.json() == {"ok": True, "log_stored": True}, r.text
        rid = await env.report_of(me, ann)
        capsys.readouterr()
        r = await env.log(adm, rid)
        assert r.status_code == 200, r.text
        lines = [x for x in capsys.readouterr().out.splitlines() if x.startswith("[PLAYER-REPORT]")]
        said = "[PLAYER-REPORT] log of %s downloaded by ...%s (" % (rid, adm.steam[-4:])
        assert len(lines) == 1 and lines[0].startswith(said), lines
        assert adm.steam not in lines[0], lines
    run_env(monkeypatch, body, prefix="plrtail")
