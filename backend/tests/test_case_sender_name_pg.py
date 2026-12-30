"""The display name of a deleted account in moderation_cases.evidence, on PostgreSQL.

A case of a reported mail, or of mail counted as spam, holds the sender's name. The
account deletion leaves it, because it writes case rows only in its last statement, under
a proof of its own (test_mail_case_scrub_pg.py). The janitor's pass over the case rows
takes it out: main._mail_case_names_pass, the last step of main._mail_case_scrub_pass.

The schedules are test_mail_case_scrub_pg.py's: one case schema per case through inv_pg
(CF_TEST_PG_DSN), the real handlers of main.py.
"""

import asyncio
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

from inv_pg import Req, case  # noqa: E402
from test_mail_case_scrub_pg import (  # noqa: E402
    BOUND, _arm, _both_halves_seed, _case_row, _delete, _finish, _held, _parked, _parks, _timed_factory)

import main  # noqa: E402

NAME = "mcn goes away"
NOBODY = "[Deleted User]"


async def _evidence(env):
    return {r["id"]: json.loads(r["e"]) for r in await env.conn.fetch(
        "SELECT id, CAST(evidence AS text) AS e FROM moderation_cases")}


async def _versions(env):
    """Where each case row's version stands: a row written again stands elsewhere."""
    return {r["id"]: (r["c"], r["x"]) for r in await env.conn.fetch(
        "SELECT id, CAST(ctid AS text) AS c, CAST(xmin AS text) AS x FROM moderation_cases")}


async def _reported(env, sender, reporter):
    """`sender` writes to `reporter`, who reports it: (the report's answer, not awaited)."""
    sent = await env.mail(sender, [reporter])
    assert sent.status == 200 and sent["accepted"] is True, sent
    return env.call(lambda db: main.mail_report(
        str(sent["id"]), main._MailReportReq(reason="a reason"), Req(reporter.sid), db))


def test_one_pass_takes_the_deleted_senders_name_and_nothing_else(monkeypatch, capsys):
    """Three cases on the account that goes (a real report, a spam case, a resolved one) and
    one on another sender. After the deletion the name still stands there; one pass takes it
    out of the three, and every other key and row is as it was. The next pass writes none."""
    async def body(env):
        _arm(env)
        gone, stays, other = await env.player(NAME), await env.player("mcn stays here"), await env.player()
        for sender in (gone, stays):
            assert (await (await _reported(env, sender, other))).status == 200
        await _case_row(env, gone, kind="mail_spam", evidence={"sender_name": NAME, "hits": 3})
        await _case_row(env, gone, evidence={"sender_name": NAME, "subject": NAME}, status="resolved")
        await _case_row(env, gone, evidence={"hits": 1})     # a case without a name gets none
        before = await _evidence(env)
        assert sorted(e.get("sender_name") or "" for e in before.values()) == \
            ["", NAME, NAME, NAME, "mcn stays here"], before
        assert (await _delete(env, gone)).status == 200
        assert await _evidence(env) == before, "the deletion's own statement leaves the evidence"

        capsys.readouterr()
        res = await main._mail_case_scrub_pass(env.sm)
        assert set(res) == {"armed", "checked", "deleted", "resolvers", "reporters"}, res
        assert "finished 3 sender name(s)" in capsys.readouterr().out
        after = await _evidence(env)
        assert after == {k: ({**e, "sender_name": NOBODY} if e.get("sender_name") == NAME else e)
                         for k, e in before.items()}, ("RED BEFORE: the name stands for good", after)

        stand = await _versions(env)
        await main._mail_case_scrub_pass(env.sm)
        assert await _versions(env) == stand, "a pass with nothing to do wrote rows"
    case(monkeypatch, body, prefix="mcn")


def test_a_held_case_is_skipped_and_the_senders_row_is_not_waited_for(monkeypatch):
    """Under a lock_timeout of 3 s: one of two cases is held by another session, and so is
    the deleted account's players row, FOR UPDATE. The pass finishes the free case and waits
    for neither; the pass after the release finishes the other."""
    async def body(env):
        _arm(env)
        gone = await env.player(NAME)
        held, free = [await _case_row(env, gone, evidence={"sender_name": NAME}) for _ in range(2)]
        assert (await _delete(env, gone)).status == 200
        async with _held(env, "SELECT 1 FROM moderation_cases WHERE id = $1 FOR NO KEY UPDATE", held):
            async with _held(env, "SELECT 1 FROM players WHERE id = $1 FOR UPDATE", gone.id):
                await asyncio.wait_for(main._mail_case_scrub_pass(_timed_factory(env)), BOUND)
                now = await _evidence(env)
        assert (now[held]["sender_name"], now[free]["sender_name"]) == (NAME, NOBODY), now
        await main._mail_case_scrub_pass(env.sm)
        assert (await _evidence(env))[held]["sender_name"] == NOBODY
    case(monkeypatch, body, prefix="mcn")


def test_a_report_that_read_the_name_before_the_deletion_loses_it_too(monkeypatch):
    """A report stands before its case row with the name in hand; the sender's account is
    deleted meanwhile; then the report writes the case. The next pass finds it."""
    async def body(env):
        _arm(env)
        gone, other = await env.player(NAME), await env.player()
        report = await _reported(env, gone, other)
        spot = _parks(env)("INSERT INTO moderation_cases", "before")
        task = deletion = None
        try:
            task = asyncio.ensure_future(report)
            await _parked(spot, task)
            deletion = await asyncio.wait_for(_delete(env, gone), BOUND)
        finally:
            (answer,) = await _finish([task], [spot])
        assert deletion.status == 200 and answer.status == 200, (deletion, answer)
        assert [e["sender_name"] for e in (await _evidence(env)).values()] == [NAME], "fixture"
        await main._mail_case_scrub_pass(env.sm)
        assert [e["sender_name"] for e in (await _evidence(env)).values()] == [NOBODY]
    case(monkeypatch, body, prefix="mcn")


def test_an_error_in_this_step_leaves_the_pass_its_counts(monkeypatch, capsys):
    """The statement fails: the pass still returns what its two older halves finished, the
    step has a line of its own, and the next pass takes the name."""
    async def body(env):
        _arm(env)
        gone = await env.player(NAME)
        cid = await _case_row(env, gone, evidence={"sender_name": NAME})
        assert (await _delete(env, gone)).status == 200
        await _both_halves_seed(env)
        capsys.readouterr()
        with env.rewriting("SET evidence = jsonb_set(", "SET no_such_column = jsonb_set(") as hits:
            res = await main._mail_case_scrub_pass(env.sm)
        assert hits and (res["reporters"], res["resolvers"]) == (1, 1), res
        assert "[MAIL-CASE-SCRUB] sender names, next pass again: " in capsys.readouterr().out
        assert (await _evidence(env))[cid]["sender_name"] == NAME, "fixture: the step failed"
        await main._mail_case_scrub_pass(env.sm)
        assert (await _evidence(env))[cid]["sender_name"] == NOBODY
    case(monkeypatch, body, prefix="mcn")


def test_the_statement_is_the_janitors_and_postgresql_takes_it(monkeypatch):
    """It is in the boot self-test's inventory, reached from queue_cleanup_loop, and the
    self-test's own check explains it."""
    async def body(env):
        found = [s for s in main._janitor_sql_inventory()["statements"] if s["sql"] == main._CASE_SENDER_NAME_SQL]
        assert found, "not in the inventory"
        async with env.sm() as db:
            for s in found:
                verdict, detail = await main._janitor_check_statement(db, s)
                assert verdict in ("explained", "executed_rolled_back"), (verdict, detail)
                await db.rollback()
    case(monkeypatch, body, prefix="mcn")
