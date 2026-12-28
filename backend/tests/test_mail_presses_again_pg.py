"""Mail and moderation: a press whose answer was lost and that is made again gets the same answer, on PostgreSQL.

  BL1  a block that stands is "blocked" again although the list is full;  BL2  a new one is refused then, as before;
  RE1  a report made again finds its case although the mail is gone;
  CE1  the same censored text under its key counts once;  CE2  another text under that key, and the same text under another
       key, count each;
  BG1  the same bulk permission within a minute keeps its end;  BG2  after a minute, or with another number, it has a new one."""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, "..", "api"), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from inv_pg import Req, case, key  # noqa: E402

import main  # noqa: E402
from mail_watch_kit import mutant, red  # noqa: E402

CENSORED = "you %s here" % next(iter(main._CHAT_CENSOR_TERMS))


async def blocks(env):
    a, b, c, d = await env.players(4)
    env.mp.setattr(main, "MAIL_BLOCKS_MAX", 2)

    async def block(p):
        return await env.call(lambda db: main.mail_block_add(main._MailBlockReq(steam_id=p.sid), Req(a.sid), db))
    for p in (b, c):
        assert (await block(p)).status == 200, "BL1 the first press"
    again, new = await block(c), await block(d)
    assert (again.status, again.get("status")) == (200, "blocked"), ("BL1", again)
    assert (new.status, new.body) == (400, "too_many_blocks"), ("BL2", new)
    assert await env.conn.fetchval("SELECT COUNT(*) FROM mail_blocks WHERE blocker_id = $1", a.id) == 2, "BL2 rows"


async def report(env):
    a, b = await env.players(2)
    mid = (await env.mail(a, [b]))["id"]

    async def press():
        return await env.call(lambda db: main.mail_report(mid, main._MailReportReq(reason="so"), Req(b.sid), db))
    first = await press()
    assert first.status == 200, ("RE1 the first press", first)
    await env.conn.execute("DELETE FROM mail_messages WHERE id = CAST($1 AS uuid)", mid)
    again = await press()
    assert again == first, ("RE1", again)
    assert await env.conn.fetchval("SELECT COUNT(*) FROM moderation_cases") == 1, "RE1 cases"


async def censored(env):
    a, b = await env.players(2)
    k = key()

    async def press(text, under):
        ans = await env.mail(a, [b], body=text, k=under)
        assert (ans.status, ans.body) == (400, "censored"), ("CE1 the answer", ans)
        return await env.conn.fetchval("SELECT COUNT(*) FROM mail_censor_hits WHERE sender_id = $1", a.id)
    assert await press(CENSORED, k) == 1, "CE1 the first press"
    n = await press(CENSORED, k)
    assert n == 1, ("CE1", n)
    n = (await press(CENSORED + " too", k), await press(CENSORED, key()))
    assert n == (2, 3), ("CE2", n)
    hits = await env.conn.fetchval("SELECT CAST(evidence->>'censor_hits_day' AS integer) FROM moderation_cases")
    assert hits == main.MAIL_SPAM_CENSOR_HITS == 3, ("CE2 the case", hits)


async def bulk(env):
    a, b = await env.players(2)
    await env.conn.execute("INSERT INTO admin_users (steam_id, notes) VALUES ($1, 'a test admin')", a.sid)

    async def signed(*_a, **_kw):
        return None
    env.mp.setattr(main, "_require_admin", signed)

    async def press(n=50, days=7):
        req = main._AdminMailBulkGrantReq(admin_steam_id=a.sid, hmac_signature="", steam_id=b.sid, max_recipients=n, days=days)
        ans = await env.call(lambda db: main.admin_mail_bulk_grant(req, db))
        assert ans.status == 200 and ans["max_recipients"] == n, ("BG1 the answer", ans)
        return await env.conn.fetchval("SELECT expires_at FROM mail_bulk_grants WHERE steam_id = $1", b.sid)
    first, again = await press(), await press()
    assert again == first, ("BG1", str(again - first))
    new = await press(n=60)
    assert new > first, ("BG2", "another number")
    await env.conn.execute("UPDATE mail_bulk_grants SET granted_at = granted_at - interval '61 seconds',"
                           " expires_at = expires_at - interval '61 seconds'")
    old = await env.conn.fetchval("SELECT expires_at FROM mail_bulk_grants")
    new = await press(n=60)
    assert new > old, ("BG2", "after a minute")


SCENES = {"blocks": blocks, "report": report, "censored": censored, "bulk": bulk}
MUTANTS = {
    "the-cap-is-asked-first": ("BL1", "blocks", "mail_block_add",
                               [(" AND blocked_id <> :t", " AND CAST(:t AS uuid) IS NOT NULL")]),
    "the-mail-is-asked-first": ("RE1", "report", "mail_report", [("if prior is not None:", "if False:")]),
    "every-press-counts": ("CE1", "censored", "_mail_censor_or_raise",
                           [("mail_censor_hits WHERE sender_id = CAST(:sid AS uuid)", "mail_censor_hits WHERE false")]),
    "a-key-counts-once": ("CE2", "censored", "_mail_censor_or_raise", [("(str(key), *fields)", "(str(key),)")]),
    "the-end-moves": ("BG1", "bulk", "admin_mail_bulk_grant", [("make_interval(secs => 60)", "make_interval(secs => 0)")]),
    "the-end-stays-for-ever": ("BG2", "bulk", "admin_mail_bulk_grant",
                               [("make_interval(secs => 60)", "make_interval(days => 60)")]),
}


@pytest.mark.parametrize("name", sorted(SCENES))
def test_a_second_press_gets_the_first_answer(monkeypatch, name):
    case(monkeypatch, SCENES[name], prefix="mwpress")


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_each_rule_is_seen(monkeypatch, name):
    tag, scene, fn, pairs = MUTANTS[name]
    mutant(monkeypatch, main, fn, pairs)
    with red(tag):
        case(monkeypatch, SCENES[scene], prefix="mwpresm")
