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
  M2   the window is 24 hours from a filing's acceptance, however long the
       transaction that wrote it had stood open: the submit reads the
       database's clock once under the reporter's lock, and the count, the
       filing's stamp and the clean-up take that one value. The reading
       without locks and the games route count against the clock as it
       stands when they run.
  R14  the admin log download's log line carries the admin's account id
       shortened as the bot's _discord_tail shortens an id, never whole.

The claims over the sources are test_player_report_l2fix.py's.
"""
import asyncio
import json
import os
import sys
from datetime import timedelta

import pytest
from sqlalchemy import event

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))
sys.path.insert(0, HERE)

import main  # noqa: E402
import player_report_rules as rules  # noqa: E402
from test_player_reports_pg import (DAY, HOUR, LOG, MINUTE, SUBMIT, code, held_identity, lock_waiters,  # noqa: E402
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
        answers = sorted([code(await t) for t in tasks], key=repr)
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


# -- M2: one reading of the database's clock, made under the reporter's lock ----------------

CLOCK = "SELECT clock_timestamp()"
# The submit's own backend while it waits for its body: the transaction the
# gate's statements began, still open. xact_start is what now() answers in it.
STANDING = ("SELECT xact_start FROM pg_stat_activity WHERE datname = current_database()"
            " AND state = 'idle in transaction' AND query LIKE 'SELECT value FROM runtime_settings%'")


async def submit_with_a_late_body(env, token, game, reported, wait, while_it_waits=None):
    """A submit without a log whose body arrives `wait` seconds after the
    route's first statements. Returns (the answer, the start of its
    transaction, the database's clock when the body had arrived). What
    `while_it_waits` does is done inside the wait, given the start of that
    transaction."""
    raw = json.dumps(env.body("1v1", game, reported)).encode()
    seen = {}

    async def chunks():
        yield raw[:1]
        standing = await env.conn.fetch(STANDING)
        # The scenario's own ground: the gate's transaction stands open here.
        assert len(standing) == 1, "no single transaction of the submit stands while its body arrives: %r" % (standing,)
        seen["began"] = standing[0]["xact_start"]
        if while_it_waits is not None:
            await while_it_waits(seen["began"])
        await asyncio.sleep(wait)
        seen["arrived"] = await env.conn.fetchval(CLOCK)
        yield raw[1:]
    r = await env.call("POST", SUBMIT, token, raw=chunks())
    assert seen["arrived"] - seen["began"] >= timedelta(seconds=wait), seen
    return r, seen["began"], seen["arrived"]


async def put_filing(env, p, filed_at):
    return await env.conn.fetchval(
        "INSERT INTO player_report_filings (reporter_id, filed_at) VALUES ($1, $2) RETURNING id", p.pid, filed_at)


async def filed(env, p):
    """The account's filings, oldest first: [(id, filed_at)]."""
    return [(x["id"], x["filed_at"]) for x in await env.conn.fetch(
        "SELECT id, filed_at FROM player_report_filings WHERE reporter_id = $1 ORDER BY filed_at, id", p.pid)]


def test_m2_the_window_runs_24_hours_from_a_filings_acceptance_however_long_its_transaction_stood(monkeypatch):
    """The first filing is accepted four seconds after its transaction began,
    its subject is deleted, four newer filings follow. Just before 24 hours
    after its ACCEPTANCE it still counts, so the sixth report is refused.
    Time moves on by putting the first filing back."""
    async def body(env):
        me, *others = await env.players(6)
        token = await env.session(me.steam)
        games = [await seed_game(env.conn, "1v1", [me.pid, o.pid], ago=(i + 1) * HOUR)
                 for i, o in enumerate(others)]
        r, began, arrived = await submit_with_a_late_body(env, token, games[0], others[0].steam, 4)
        assert r.status_code == 200 and r.json() == {"ok": True, "log_stored": False}, r.text
        answered = await env.conn.fetchval(CLOCK)
        [(first, stamp)] = await filed(env, me)
        for g, o in zip(games[1:4], others[1:4]):
            assert (await env.submit(token, "1v1", g, o.steam)).status_code == 200
        await env.delete_account(others[0])
        await put_filing(env, me, await env.conn.fetchval(CLOCK))          # the fourth newer one
        assert await filings(env, me) == 5 and await env.count() == 3

        async def now_is_a_day_and_a_quarter_second_after(moment):
            now = await env.conn.fetchval(CLOCK)
            await env.conn.execute("UPDATE player_report_filings SET filed_at = $2 WHERE id = $1", first,
                                   stamp - (DAY + timedelta(milliseconds=250) - (now - moment)))
        # A quarter second past 24 hours after that TRANSACTION began, which is
        # three and three quarter seconds short of 24 hours after its acceptance.
        await now_is_a_day_and_a_quarter_second_after(began)
        before = await filed(env, me)
        r = await env.submit(token, "1v1", games[4], others[4].steam)
        assert code(r) == (429, "report_limit"), r.text
        assert await filed(env, me) == before and before[0][0] == first
        # The control: a quarter second past 24 hours after its acceptance it counts no more.
        await now_is_a_day_and_a_quarter_second_after(stamp)
        r = await env.submit(token, "1v1", games[4], others[4].steam)
        assert r.status_code == 200, r.text
        # The stamp is the time of the acceptance: after the body, before the answer.
        assert arrived <= stamp <= answered, (began, arrived, stamp, answered)
    run_env(monkeypatch, body, prefix="plrlate")


def test_m2_a_filing_whose_24_hours_end_while_the_body_arrives_is_not_counted(monkeypatch):
    """Both readings of rule 9 count against the clock as it stands when they
    run: at the start of the transaction the reporter had five filings inside
    the window, at the reading one of them is a second past it."""
    async def body(env):
        me, ann = await env.players(2)
        token = await env.session(me.steam)
        g = await seed_game(env.conn, "1v1", [me.pid, ann.pid])

        async def five(began):
            await put_filing(env, me, began - DAY + timedelta(seconds=1))
            for i in range(4):
                await put_filing(env, me, began - (i + 1) * HOUR)
        r, began, arrived = await submit_with_a_late_body(env, token, g, ann.steam, 2, five)
        assert r.status_code == 200, r.text
        mine = await filed(env, me)
        assert len(mine) == 6 and mine[0][1] == began - DAY + timedelta(seconds=1), mine   # kept, not counted
        assert await remaining(env, token) == 0
        r = await env.submit(token, "1v1", g, ann.steam)
        assert code(r) == (409, "already_reported"), r.text
    run_env(monkeypatch, body, prefix="plrends")


def test_m2_the_clean_up_measures_its_48_hours_to_the_acceptance(monkeypatch):
    """A filing that passes 48 hours while the body arrives is deleted by that
    submit; one a minute short of them at the acceptance stays."""
    async def body(env):
        me, ann = await env.players(2)
        token = await env.session(me.steam)
        g = await seed_game(env.conn, "1v1", [me.pid, ann.pid])
        ids = {}

        async def old(began):
            ids["gone"] = await put_filing(env, me, began - 2 * DAY + timedelta(seconds=1))
            ids["kept"] = await put_filing(env, me, began - 2 * DAY + MINUTE)
        r, began, arrived = await submit_with_a_late_body(env, token, g, ann.steam, 2, old)
        assert r.status_code == 200, r.text
        mine = await filed(env, me)
        assert [i for i, _ in mine[:1]] == [ids["kept"]] and len(mine) == 2, (ids, mine)
        assert mine[1][1] >= arrived, (arrived, mine)
    run_env(monkeypatch, body, prefix="plrclean")


@pytest.mark.parametrize("log_text", [None, LOG], ids=["without-a-log", "with-a-log"])
def test_m2_a_submit_that_waited_for_the_reporters_lock_is_stamped_after_it_was_given(monkeypatch, log_text):
    """The clock is read UNDER the lock: a filing carries no time before the
    lock was given, with a log (whose write transaction begins at the lock)
    and without one; and the count, the stamp and the clean-up of a submit
    are given that one value."""
    async def body(env):
        me, ann = await env.players(2)
        token = await env.session(me.steam)
        g = await seed_game(env.conn, "1v1", [me.pid, ann.pid])
        monkeypatch.setattr(main, "FORMATION_LOCK_TIMEOUT_MS", 20000)
        sent = []

        def seen(conn, cursor, statement, parameters, context, executemany):
            sent.append((" ".join(statement.split()), tuple(parameters or ())))
        event.listen(env._engine, "before_cursor_execute", seen)
        try:
            blocker, held = await held_identity(env, me.steam)
            try:
                task = asyncio.ensure_future(env.submit(token, "1v1", g, ann.steam, log_text=log_text))
                waiting = await lock_waiters(env, blocker.get_server_pid(), 1)
                assert len(waiting) == 1 and not task.done(), waiting
                given = await env.conn.fetchval(CLOCK)
            finally:
                await held.rollback()
                await blocker.close()
            r = await task
        finally:
            event.remove(env._engine, "before_cursor_execute", seen)
        assert r.status_code == 200 and r.json()["log_stored"] is (log_text is not None), r.text
        [(_, stamp)] = await filed(env, me)
        assert stamp >= given, "stamped %s before the lock was given" % (given - stamp)
        # One value, read once after the last lock, for all three statements.
        locked = max(i for i, (s, _) in enumerate(sent) if "pg_advisory_xact_lock" in s)
        under = sent[locked + 1:]
        assert [s for s, _ in under].count(CLOCK) == 1, [s for s, _ in under]
        given_the_value = [s for s, p in under if stamp in p]
        assert [" ".join(s.split()[:3]) for s in given_the_value] == [
            "SELECT COUNT(*) FROM", "INSERT INTO player_report_filings", "DELETE FROM player_report_filings"], under
        assert all("now()" not in s for s in given_the_value), given_the_value
    run_env(monkeypatch, body, prefix="plrgiven")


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
