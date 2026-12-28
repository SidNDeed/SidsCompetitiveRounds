"""One bug report sent twice is one report (POST /api/v1/bug-reports), on PostgreSQL.

The same player, the same words and the same log within ten minutes get the first one's answer; then the quota of ten a day is
asked, then the row is written, all under the player's identity lock. So:
  RP1  the same post twice: one row, one answer;
  RP2  the tenth report sent twice: the first one's answer, not 429;
  RP3  two different reports at once at the last free place: one is filed, one gets 429;
  RP4  the same words with another log (a new freeze), other words, other steps, or after ten minutes: a new report;
  RP5  a report whose log was lost and that is sent again with a log that lands: filed, with the log.
Each rule has a mutant that turns exactly its own case red."""
import asyncio
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, "..", "api"), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from inv_pg import Req, case  # noqa: E402

import main  # noqa: E402
import schemas  # noqa: E402
from mail_watch_kit import mutant, red  # noqa: E402


async def post(env, p, words="the game froze", log="line one\nline two", steps=None):
    req = schemas.BugReportRequest(steam_id=p.sid, display_name=p.name, mod_version="1.42.0", description=words,
                                   repro_steps=steps, log_text=log)
    return await env.call(lambda db: main.submit_bug_report(req, Req(p.sid), db))


async def rows(env, p):
    return await env.conn.fetch("SELECT id, bug_number, log_filename, log_bytes FROM bug_reports WHERE steam_id = $1"
                                " ORDER BY bug_number", p.sid)


async def filed(env, p, n):
    """`n` reports of today that are not the case's own."""
    await env.conn.execute("INSERT INTO bug_reports (steam_id, description, created_at)"
                           " SELECT $1, 'older ' || g, NOW() - INTERVAL '3 hours' FROM generate_series(1, $2) g",
                           p.sid, n)


async def twice(env):
    p = await env.player()
    one, two = await post(env, p), await post(env, p)
    assert one.status == 200 and one["log_persisted"] is True, ("setup", one)
    got = await rows(env, p)
    assert len(got) == 1 and two == one, ("RP1", len(got), one, two)
    assert await env.conn.fetchval("SELECT count(*) FROM bug_report_events e JOIN bug_reports b ON b.id = e.bug_report_id"
                                   " WHERE b.steam_id = $1", p.sid) == 1, ("RP1", "events")
    assert not main._auto_logs._MARKERS_IN_FLIGHT, ("RP1", "a name stayed registered")


async def tenth_twice(env):
    p = await env.player()
    await filed(env, p, 9)
    one, two = await post(env, p), await post(env, p)
    assert one.status == 200, ("setup", one)
    assert two == one and len(await rows(env, p)) == 10, ("RP2", two)
    other = await post(env, p, words="something else")
    assert other.status == 429, ("setup: the quota is full", other)


async def two_at_once(env):
    """Both have passed the early count before either files: the lock and the count behind it decide."""
    p = await env.player()
    await filed(env, p, 9)
    real, mark, gate, inside = main._auto_logs._end_transaction, main._mark_mod_seen, asyncio.Event(), []

    async def slow_mark(db, player):
        await asyncio.sleep(0.5)          # behind the count, before the commit: the other one counts meanwhile, or waits
        await mark(db, player)
    env.mp.setattr(main, "_mark_mod_seen", slow_mark)

    async def meet(db):
        await real(db)
        inside.append(1)
        if len(inside) == 2:
            gate.set()
        await asyncio.wait_for(gate.wait(), 20)
    env.mp.setattr(main._auto_logs, "_end_transaction", meet)
    try:
        got = await asyncio.gather(post(env, p, words="freeze A", log=None), post(env, p, words="freeze B", log=None))
    finally:
        env.mp.setattr(main._auto_logs, "_end_transaction", real)
        env.mp.setattr(main, "_mark_mod_seen", mark)
    assert len(inside) == 2, ("setup: both passed the early count", inside)
    assert sorted(a.status for a in got) == [200, 429] and len(await rows(env, p)) == 10, ("RP3", got)


async def new_reports(env):
    p = await env.player()
    first = await post(env, p)
    again = [await post(env, p, log="line one\nline three"), await post(env, p, log=None),
             await post(env, p, words="the game froze again"), await post(env, p, steps="open the menu")]
    assert [a.status for a in again] == [200] * 4, ("RP4", again)
    assert len({a["id"] for a in again} | {first["id"]}) == 5 == len(await rows(env, p)), ("RP4", again)
    for k, v in list(main._BUG_REPORT_RECENT.items()):
        main._BUG_REPORT_RECENT[k] = v[:2] + (v[2] - 601,) + v[3:]
    late = await post(env, p)
    assert late.status == 200 and late["id"] != first["id"], ("RP4", "after ten minutes", late)


async def lost_then_stored(env):
    p = await env.player()

    def refuse(path):
        raise OSError("no space left on device")
    real = main._auto_logs._stamp_marker
    env.mp.setattr(main._auto_logs, "_stamp_marker", refuse)
    try:
        one, same = await post(env, p), await post(env, p)
    finally:
        env.mp.setattr(main._auto_logs, "_stamp_marker", real)
    assert one.status == 200 and one["log_persisted"] is False and same == one, ("setup", one, same)
    two = await post(env, p)
    assert two["log_persisted"] is True and two["id"] != one["id"], ("RP5", two)
    assert len(await rows(env, p)) == 2, ("RP5", await rows(env, p))


SCENES = {"RP1": twice, "RP2": tenth_twice, "RP3": two_at_once, "RP4": new_reports, "RP5": lost_then_stored}


def _run(monkeypatch, tmp_path, body):
    async def go(env):
        env.mp.setattr(main, "BUG_REPORT_LOG_DIR", str(tmp_path))
        env.mp.setattr(main, "_BUG_REPORT_RECENT", {})
        await body(env)
    case(monkeypatch, go, prefix="bugrep")


@pytest.mark.parametrize("tag", sorted(SCENES))
def test_a_report_is_filed_once_for_each_thing_reported(monkeypatch, tmp_path, tag):
    _run(monkeypatch, tmp_path, SCENES[tag])


MUTANTS = {
    # the rule taken out: (the case that must turn red, the function, old, new)
    "no repeat is looked for": ("RP1", "submit_bug_report", "        if first is not None:\n", "        if False:\n"),
    "the early count refuses a repeat": (
        "RP2", "submit_bug_report", "not any(k[:3] == words for k in _bug_report_recent())", "True"),
    "no count under the lock": (
        "RP3", "submit_bug_report", "        if not admin_exempt:\n            await _quota_or_raise()\n", ""),
    "the lock is shared": ("RP3", "submit_bug_report", ", exclusive=(req.steam_id,)", ""),
    "the log is not compared": (
        "RP4", "submit_bug_report", "log_sum = data[-8:] + str(len(data)).encode()", "log_sum = b''"),
    "ten minutes do not end": ("RP4", "_bug_report_recent", "> BUG_REPORT_REPEAT_S", "> 10 ** 9"),
    "a lost log swallows the next one": ("RP5", "_bug_report_repeated", " or (stored and not seen[1])", ""),
}


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_each_mutant_is_seen(monkeypatch, tmp_path, name):
    tag, fn, old, new = MUTANTS[name]

    async def body(env):
        mutant(env.mp, main, fn, [(old, new)])
        with red(tag):
            await SCENES[tag](env)
    _run(monkeypatch, tmp_path, body)
