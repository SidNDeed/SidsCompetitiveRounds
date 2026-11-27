"""BAN-MAIL-1 on PostgreSQL: who gets an appeal, what reaches the banned reader, and what never does
(RULING-BAN-MAIL-T0 section 3 and section 5, M3).

Step 5: every live admin gets the appeal as an ordinary delivered copy (GET /api/v1/mail/inbox shows it, kind
ban_appeal), whatever the admin's mail_from and blocks; not an admin under an active ban, not a deleted admin's
row, not the sender. The inbox revision moves for each copy. One #scr-admin post per appeal, to
MAIL_ADMIN_CHANNEL_ID, holding the plain name and no id; a failing post leaves the appeal sent.

CF_TEST_PG_DSN names the lane database (cf_pg.require_live_pg).
"""
import ast
import glob
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.normpath(os.path.join(HERE, "..", "api"))
for _p in (API, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from inv_pg import case  # noqa: E402

import main  # noqa: E402
import ban_mail_kit as K  # noqa: E402


def test_every_live_admin_gets_the_appeal_in_the_ordinary_inbox(monkeypatch):
    out = {}

    async def body(env):
        K.world(env)
        K.steam(env), K.seen(env)
        a1 = await K.admin_with_session(env, "Admin One")
        a2 = await K.admin_with_session(env, "Admin Two")
        a3 = await K.admin_with_session(env, "Admin Banned")
        a4 = await K.admin_with_session(env, "Admin Deleted")
        await env.conn.execute("UPDATE players SET mail_from = 'nobody' WHERE id = $1", a2.id)
        async with K._client(env) as c:
            p, token = await K.banned(env, c, a1.sid, "Appealing Account")
            await env.conn.execute("INSERT INTO mail_blocks (blocker_id, blocked_id) VALUES ($1, $2)", a1.id, p.id)
            await env.conn.execute(
                "INSERT INTO player_bans (id, steam_id, reason, banned_by_steam_id, banned_at, expires_at)"
                " VALUES (gen_random_uuid(), $1, 'admin banned', $2, NOW(), NOW() + INTERVAL '1 day')",
                a3.sid, a1.sid)
            await env.conn.execute("UPDATE players SET deleted_at = NOW() WHERE id = $1", a4.id)
            revs = dict(await env.conn.fetch("SELECT recipient_id, rev FROM mail_inbox_rev"))
            r = await K.appeal(c, token, subject="Appeal subject", body="Appeal body text")
            out["sent"] = (r.status_code, r.json())
            mid = r.json()["id"]
            out["copies"] = sorted((x["recipient_id"], x["kind"], x["delivery"]) for x in await env.conn.fetch(
                "SELECT recipient_id, kind, delivery FROM mail_recipients WHERE message_id = $1::uuid", mid))
            out["msg"] = dict(await env.conn.fetchrow(
                "SELECT kind, thread_id::text AS thread_id, in_reply_to, sender_id, recipient_count, via"
                "  FROM mail_messages WHERE id = $1::uuid", mid))
            after = dict(await env.conn.fetch("SELECT recipient_id, rev FROM mail_inbox_rev"))
            out["moved"] = sorted(k for k in after if after[k] != revs.get(k))
            for a in (a1, a2):
                r = await c.get("/api/v1/mail/inbox", headers=K.sh(a))
                out[a.name] = [(m["id"], m.get("kind")) for m in r.json().get("messages", r.json().get("items", []))] \
                    if r.status_code == 200 else (r.status_code, r.text[:200])
            out["posts"] = [(x["channel_id"], x["content"]) for x in await env.conn.fetch(
                "SELECT channel_id, content FROM pending_channel_posts")]
            out["ids"] = (mid, p, a1, a2)
    case(monkeypatch, body, prefix="bmail")
    mid, p, a1, a2 = out["ids"]
    assert out["sent"][0] == 200
    assert out["copies"] == sorted([(a1.id, "to", "delivered"), (a2.id, "to", "delivered")]), out["copies"]
    msg = out["msg"]
    assert msg["kind"] == "ban_appeal" and msg["thread_id"] == mid and msg["in_reply_to"] is None, msg
    assert msg["sender_id"] == p.id and msg["recipient_count"] == 2 and msg["via"] == "game", msg
    assert out["moved"] == sorted([a1.id, a2.id]), out["moved"]
    for a in (a1, a2):
        assert (mid, "ban_appeal") in out[a.name], (a.name, out[a.name])
    (channel, content), = out["posts"]
    assert channel == main.MAIL_ADMIN_CHANNEL_ID and "Appealing Account" in content and "Appeal subject" in content
    assert p.sid not in content and "Appeal body text" in content, content


@pytest.mark.parametrize("mutant", [False, True])
def test_the_appeal_skips_the_sender_who_is_an_admin_and_a_failing_post_leaves_it_sent(monkeypatch, mutant):
    """The appealing admin gets no copy. The #scr-admin post fails IN THE DATABASE (a check planted on
    pending_channel_posts refuses the admin channel's row, so the post's INSERT fails inside its savepoint): the
    appeal still commits, its copy stands, no post row. MUTANT: the handler without the savepoint (`async with
    db.begin_nested():` read as `if True:`) loses the appeal: the failed insert aborts the send's transaction."""
    out = {}

    async def body(env):
        K.world(env)
        K.steam(env), K.seen(env)
        if mutant:
            K.route_mutant(env, "POST", K.APPEAL, "async with db.begin_nested():", "if True:")
        a1 = await K.admin_with_session(env, "Admin Keeper")
        a2 = await K.admin_with_session(env, "Admin Appealing")
        async with K._client(env) as c:
            await K._ban(c, a1.sid, a2.sid)
            r = await K.mint(c, a2.sid)
            token = r.json()["ban_token"]
            await env.conn.execute(
                "ALTER TABLE pending_channel_posts ADD CONSTRAINT bmail_post_refused"
                " CHECK (channel_id <> '%s') NOT VALID" % main.MAIL_ADMIN_CHANNEL_ID)
            try:
                r = await K.appeal(c, token)
            finally:
                await env.conn.execute("ALTER TABLE pending_channel_posts DROP CONSTRAINT bmail_post_refused")
            out["sent"] = r.status_code
            out["rows"] = [x["id"] for x in await env.conn.fetch(
                "SELECT id::text AS id FROM mail_messages WHERE kind = 'ban_appeal' AND sender_id = $1", a2.id)]
            out["copies"] = [x["recipient_id"] for x in await env.conn.fetch(
                "SELECT r.recipient_id FROM mail_recipients r JOIN mail_messages m ON m.id = r.message_id"
                " WHERE m.kind = 'ban_appeal' AND m.sender_id = $1", a2.id)]
            out["posts"] = await env.conn.fetchval("SELECT count(*) FROM pending_channel_posts")
            out["ids"] = (a1.id, a2.id)
    case(monkeypatch, body, prefix="bmail")
    keeper, appealing = out["ids"]
    assert out["posts"] == 0, out
    if mutant:
        assert out["rows"] == [] and out["copies"] == [], out
    else:
        assert out["sent"] == 200 and len(out["rows"]) == 1 and out["copies"] == [keeper], out


# -- step 6: the ban page (GET /api/v1/ban/appeal), the 'ban_page' copy, BAN-R6 and BAN-R7 -------------------

def _no_admin_in(text, admins):
    """None of the admins' names or ids stands in `text`."""
    return [w for a in admins for w in (a.name, a.sid, str(a.id)) if w in text]


@pytest.mark.parametrize("mail_from", ["everyone", "played", "nobody"])
def test_a_reply_reaches_the_ban_page_as_admin_whatever_mail_from_and_names_no_admin(monkeypatch, mail_from):
    out = {}

    async def body(env):
        K.world(env)
        K.steam(env), K.seen(env)
        a1 = await K.admin_with_session(env, "Admin Answering")
        a2 = await K.admin_with_session(env, "Admin Reading")
        async with K._client(env) as c:
            p, token = await K.banned(env, c, a1.sid, "Page Account")
            await env.conn.execute("UPDATE players SET mail_from = $2 WHERE id = $1", p.id, mail_from)
            mid = (await K.appeal(c, token, subject="Page subject", body="Page body")).json()["id"]
            r = await K.reply(c, a1, mid, body="Reply from the admins")
            out["reply"] = (r.status_code, r.text[:200])
            rid = r.json().get("id")
            out["copy"] = await env.conn.fetchval(
                "SELECT delivery FROM mail_recipients WHERE message_id = $1::uuid AND recipient_id = $2", rid, p.id)
            r = await K.thread(c, token)
            out["page"] = (r.status_code, r.json(), r.text)
            r = await c.get(K.ME, headers=K.bh(token))
            out["rev"] = r.json()["appeal_rev"]
            out["admins"] = (a1, a2)
    case(monkeypatch, body, prefix="bmail")
    assert out["reply"][0] == 200, out["reply"]
    assert out["copy"] == "ban_page", out["copy"]
    status, page, raw = out["page"]
    assert status == 200 and list(page) == ["items", "next_cursor"] and page["next_cursor"] is None, page
    assert [(i["from"], i["subject"], i["body"]) for i in page["items"]] == [
        ("admin", "Re: Page subject", "Reply from the admins"), ("you", "Page subject", "Page body")], page
    assert all(list(i) == K.ITEM_KEYS for i in page["items"]), page
    assert _no_admin_in(raw, out["admins"]) == [], raw
    assert out["rev"] == 2


def test_a_block_stops_the_reply_and_a_suppressed_copy_is_never_shown(monkeypatch):
    out = {}

    async def body(env):
        K.world(env)
        K.steam(env), K.seen(env)
        a1 = await K.admin_with_session(env, "Admin Blocked")
        async with K._client(env) as c:
            p, token = await K.banned(env, c, a1.sid, "Blocking Account")
            await env.conn.execute("INSERT INTO mail_blocks (blocker_id, blocked_id) VALUES ($1, $2)", p.id, a1.id)
            mid = (await K.appeal(c, token)).json()["id"]
            rid = (await K.reply(c, a1, mid)).json()["id"]
            out["copy"] = await env.conn.fetchval(
                "SELECT delivery FROM mail_recipients WHERE message_id = $1::uuid AND recipient_id = $2", rid, p.id)
            out["page"] = [i["from"] for i in (await K.thread(c, token)).json()["items"]]
            out["rev"] = (await c.get(K.ME, headers=K.bh(token))).json()["appeal_rev"]
    case(monkeypatch, body, prefix="bmail")
    assert out["copy"] == "suppressed" and out["page"] == ["you"] and out["rev"] == 1, out


@pytest.mark.parametrize("mutant", [False, True])
def test_after_the_ban_a_reply_is_ordinary_mail_and_the_page_is_closed(monkeypatch, mutant):
    """A reply written after the ban's end is judged by the rules of any mail (delivered for mail_from
    everyone); the ban page answers 401; the ordinary inbox, detail, Sent and status of the player, read with
    the player's session (every GET mail read of the route table), hold no admin name or id beyond what
    ordinary mail carries for a mail written after
    the ban: the copies written DURING the ban ('ban_page') are in none of them, and the status counts none of
    them: unread 0 and the revision "" (no delivered copy ever). MUTANT: the status counting 'ban_page' copies
    as unread answers 1."""
    out = {}

    async def body(env):
        K.world(env)
        K.steam(env), K.seen(env)
        if mutant:
            K.route_mutant(env, "GET", "/api/v1/mail/status", "WHERE recipient_id = :me AND delivery = 'delivered'",
                           "WHERE recipient_id = :me AND delivery IN ('delivered', 'ban_page')")
        a1 = await K.admin_with_session(env, "Admin During")
        async with K._client(env) as c:
            p, token = await K.banned(env, c, a1.sid, "Ended Account")
            mid = (await K.appeal(c, token)).json()["id"]
            during = (await K.reply(c, a1, mid, body="Written during the ban")).json()["id"]
            await env.conn.execute("UPDATE player_bans SET unbanned_at = NOW() WHERE steam_id = $1", p.sid)
            await K.session(env, p)
            out["page"] = (await K.thread(c, token)).status_code
            reads = {}
            # every GET mail read of the route table (M3: a sweep, not a list), a message id filled with both
            # the 'ban_page' copy and the player's own appeal
            templates = sorted({r.path for r in main.app.routes if "GET" in (getattr(r, "methods", None) or ())
                                and r.path.startswith("/api/v1/mail")})
            out["templates"] = templates
            paths = [t.replace("{message_id}", x) for t in templates for x in (during, mid)
                     if "{message_id}" in t] + [t for t in templates if "{" not in t]
            for path in paths:
                r = await c.get(path, headers=K.sh(p))
                reads[path] = (r.status_code, r.text)
            out["reads"] = reads
            after = (await K.reply(c, a1, mid, body="Written after the ban")).json()["id"]
            out["after"] = await env.conn.fetchval(
                "SELECT delivery FROM mail_recipients WHERE message_id = $1::uuid AND recipient_id = $2", after, p.id)
            out["admin"], out["during"], out["mid"] = a1, during, mid
    case(monkeypatch, body, prefix="bmail")
    a1 = out["admin"]
    status, raw = out["reads"]["/api/v1/mail/status"]
    counted = json.loads(raw)
    if mutant:
        assert status == 200 and counted["unread"] == 1, counted
        return
    assert status == 200 and (counted["unread"], counted["revision"]) == (0, ""), counted
    assert out["page"] == 401 and out["after"] == "delivered", out
    # the sweep holds the five reads the note names, and every template is filled
    assert {"/api/v1/mail/inbox", "/api/v1/mail/sent", "/api/v1/mail/status",
            "/api/v1/mail/{message_id}"} <= set(out["templates"]), out["templates"]
    assert all(t.count("{") == 0 or (t.count("{") == 1 and "{message_id}" in t) for t in out["templates"]), \
        out["templates"]
    assert all("{" not in path for path in out["reads"]), sorted(out["reads"])
    for path, (status, raw) in out["reads"].items():
        assert out["during"] not in raw and "Written during the ban" not in raw, (path, status, raw[:300])
        assert _no_admin_in(raw, [a1]) == [], (path, raw[:300])
    # detail of the ban_page copy and of the own appeal: not found for the player (Sent and detail leave it out)
    assert out["reads"]["/api/v1/mail/%s" % out["during"]][0] == 404
    assert out["reads"]["/api/v1/mail/%s" % out["mid"]][0] == 404


def test_no_relay_row_for_a_ban_page_copy_and_one_for_an_admin_of_the_same_reply(monkeypatch):
    out = {}

    async def body(env):
        K.world(env)
        K.steam(env), K.seen(env)
        a1 = await K.admin_with_session(env, "Admin Relay One")
        a2 = await K.admin_with_session(env, "Admin Relay Two")
        async with K._client(env) as c:
            p, token = await K.banned(env, c, a1.sid, "Relay Account")
            for x, n in ((p, 1), (a2, 2)):
                await env.conn.execute("UPDATE players SET discord_id = $2, mail_discord_relay = TRUE WHERE id = $1",
                                       x.id, str(900000000000000000 + n))
            mid = (await K.appeal(c, token)).json()["id"]
            r = await K.reply(c, a1, mid, all=True)
            out["reply"] = (r.status_code, r.text[:200])
            rid = r.json().get("id")
            out["copies"] = dict(await env.conn.fetch(
                "SELECT recipient_id, delivery FROM mail_recipients WHERE message_id = $1::uuid", rid))
            out["dms"] = sorted(x["steam_id"] for x in await env.conn.fetch(
                "SELECT steam_id FROM pending_dms WHERE mail_id = $1::uuid", rid))
            out["ids"] = (p, a2)
    case(monkeypatch, body, prefix="bmail")
    p, a2 = out["ids"]
    assert out["reply"][0] == 200, out["reply"]
    assert out["copies"] == {p.id: "ban_page", a2.id: "delivered"}, out["copies"]
    assert out["dms"] == [a2.sid], out["dms"]


def test_a_reply_all_to_an_admins_reply_reaches_the_page_and_a_suppressed_reader_stays_suppressed(monkeypatch):
    """RULING section 3: admin A answers the appeal with reply all (the player and admin B); admin B answers
    A's reply with reply all; the player reads both on the ban page (the player's 'ban_page' copy of A's reply
    is not suppressed, so B's reply all does not force it). With the player blocking B, B's reply all gives the
    player a suppressed copy, and a reply all to it from A forces the player's copy suppressed (the reply
    core's test `== "suppressed"`)."""
    out = {}

    async def body(env):
        K.world(env)
        K.steam(env), K.seen(env)
        a = await K.admin_with_session(env, "Admin A")
        b = await K.admin_with_session(env, "Admin B")
        async with K._client(env) as c:
            p, token = await K.banned(env, c, a.sid, "Reply All Account")
            mid = (await K.appeal(c, token)).json()["id"]
            ra = (await K.reply(c, a, mid, body="A answers", all=True)).json()["id"]
            rb = await K.reply(c, b, ra, body="B answers A", all=True)
            out["rb"] = (rb.status_code, rb.text[:200])
            out["page"] = [(i["from"], i["body"]) for i in (await K.thread(c, token)).json()["items"]]
            q, qtoken = await K.banned(env, c, a.sid, "Suppressed Reader")
            await env.conn.execute("INSERT INTO mail_blocks (blocker_id, blocked_id) VALUES ($1, $2)", q.id, b.id)
            qmid = (await K.appeal(c, qtoken)).json()["id"]
            qb = (await K.reply(c, b, qmid, body="B to the blocked", all=True)).json()["id"]
            qa = (await K.reply(c, a, qb, body="A reply all", all=True)).json()["id"]
            out["q"] = [await env.conn.fetchval(
                "SELECT delivery FROM mail_recipients WHERE message_id = $1::uuid AND recipient_id = $2", m, q.id)
                for m in (qb, qa)]
    case(monkeypatch, body, prefix="bmail")
    assert out["rb"][0] == 200, out["rb"]
    assert out["page"] == [("admin", "B answers A"), ("admin", "A answers"),
                           ("you", "Please look at my ban again.")], out["page"]
    assert out["q"] == ["suppressed", "suppressed"], out["q"]


def test_the_page_pages_newest_first(monkeypatch):
    out = {}

    async def body(env):
        K.world(env)
        K.steam(env), K.seen(env)
        a1 = await K.admin_with_session(env, "Admin Pager")
        async with K._client(env) as c:
            p, token = await K.banned(env, c, a1.sid, "Pager Account")
            mid = (await K.appeal(c, token)).json()["id"]
            for n in range(4):
                await K.reply(c, a1, mid, body="reply %d" % n)
            got, cursor = [], ""
            for _ in range(5):
                r = await K.thread(c, token, limit=2, cursor=cursor)
                page = r.json()
                got.append([i["body"] for i in page["items"]])
                cursor = page["next_cursor"]
                if not cursor:
                    break
            out["got"] = got
            out["bad"] = (await K.thread(c, token, limit=2, cursor="!!")).status_code
    case(monkeypatch, body, prefix="bmail")
    assert out["got"] == [["reply 3", "reply 2"], ["reply 1", "reply 0"], ["Please look at my ban again."]], out
    assert out["bad"] == 400


# -- mutants, each with its control ---------------------------------------------------------------------------

def _fanout_mutant(kind):
    src = main._MAIL_FANOUT_SQL
    arm = src[src.index("          WHEN p.id = (SELECT mx.appeal_of"):src.index(" THEN 'ban_page'") + len(" THEN 'ban_page'")]
    assert src.count(arm) == 1
    if kind == "before_block":
        block_at = src.index("          WHEN EXISTS (SELECT 1 FROM mail_blocks b")
        rest = src.replace(arm, "")
        return rest[:block_at] + arm + rest[block_at:]
    if kind == "no_ban_condition":
        cut = arm[arm.index(" AND EXISTS (SELECT 1 FROM player_bans bp"):arm.index(" THEN 'ban_page'")]
        return src.replace(arm, arm.replace(cut, ""))
    raise ValueError(kind)


@pytest.mark.parametrize("mutant", [None, "before_block", "no_ban_condition"])
def test_the_arm_stands_after_the_block_arm_and_needs_the_active_ban(monkeypatch, mutant):
    """Control (None): a blocking reader's copy is suppressed and, after the ban, a reply is delivered. The arm
    moved before the block arm: the blocking reader's copy is 'ban_page' (red). The arm without the active-ban
    condition: after the ban the reply is 'ban_page' (red)."""
    out = {}

    async def body(env):
        K.world(env)
        K.steam(env), K.seen(env)
        if mutant is not None:
            env.mp.setattr(main, "_MAIL_FANOUT_SQL", _fanout_mutant(mutant))
        a1 = await K.admin_with_session(env, "Admin Mutant")
        async with K._client(env) as c:
            p, token = await K.banned(env, c, a1.sid, "Mutant Blocking")
            await env.conn.execute("INSERT INTO mail_blocks (blocker_id, blocked_id) VALUES ($1, $2)", p.id, a1.id)
            mid = (await K.appeal(c, token)).json()["id"]
            rid = (await K.reply(c, a1, mid)).json()["id"]
            q, qtoken = await K.banned(env, c, a1.sid, "Mutant Ended")
            qmid = (await K.appeal(c, qtoken)).json()["id"]
            await env.conn.execute("UPDATE player_bans SET unbanned_at = NOW() WHERE steam_id = $1", q.sid)
            qrid = (await K.reply(c, a1, qmid)).json()["id"]
            out["got"] = [await env.conn.fetchval(
                "SELECT delivery FROM mail_recipients WHERE message_id = $1::uuid AND recipient_id = $2", m, x)
                for m, x in ((rid, p.id), (qrid, q.id))]
    case(monkeypatch, body, prefix="bmail")
    want = {None: ["suppressed", "delivered"], "before_block": ["ban_page", "delivered"],
            "no_ban_condition": ["suppressed", "ban_page"]}[mutant]
    assert out["got"] == want, (mutant, out["got"])


@pytest.mark.parametrize("mutant", [False, True])
def test_the_page_never_reads_a_suppressed_copy(monkeypatch, mutant):
    """Control: a suppressed copy (the reader blocks the admin) is not on the page. MUTANT: the page's item
    predicate admitting 'suppressed' shows it."""
    out = {}

    async def body(env):
        K.world(env)
        K.steam(env), K.seen(env)
        if mutant:
            env.mp.setattr(main, "_BAN_APPEAL_ITEMS_FROM_SQL", main._BAN_APPEAL_ITEMS_FROM_SQL.replace(
                "r.delivery IN ('ban_page', 'delivered')", "r.delivery IN ('ban_page', 'delivered', 'suppressed')"))
        a1 = await K.admin_with_session(env, "Admin Hidden")
        async with K._client(env) as c:
            p, token = await K.banned(env, c, a1.sid, "Hidden Reader")
            await env.conn.execute("INSERT INTO mail_blocks (blocker_id, blocked_id) VALUES ($1, $2)", p.id, a1.id)
            mid = (await K.appeal(c, token)).json()["id"]
            await K.reply(c, a1, mid, body="Not for the page")
            out["page"] = [i["body"] for i in (await K.thread(c, token)).json()["items"]]
    case(monkeypatch, body, prefix="bmail")
    assert ("Not for the page" in out["page"]) is mutant, (mutant, out["page"])


# -- the appeal's mark (migration 430's mail_messages.appeal_of; FIX1 F1, ruling Q8) -------------------------

_ROOT_ARM = ("(SELECT rx.sender_id FROM mail_messages mx JOIN mail_messages rx ON rx.id = mx.thread_id"
             " WHERE mx.id = CAST(:mid AS uuid) AND rx.kind = 'ban_appeal')")
_MARK_ARM = "(SELECT mx.appeal_of FROM mail_messages mx WHERE mx.id = CAST(:mid AS uuid))"
# the page's reading by the thread root, as it stood at c5158e0d
_ROOT_PAGE = (
    " FROM mail_messages m JOIN mail_messages root ON root.id = m.thread_id"
    " WHERE root.kind = 'ban_appeal' AND root.sender_id = :pid"
    "   AND m.created_at > NOW() - make_interval(days => CAST(:days AS integer))"
    "   AND (m.sender_id = :pid OR EXISTS ("
    "        SELECT 1 FROM mail_recipients r WHERE r.message_id = m.id AND r.recipient_id = :pid"
    "           AND r.delivery IN ('ban_page', 'delivered') AND r.deleted_at IS NULL))")


def _root_fanout():
    """_MAIL_FANOUT_SQL with its arm reading the thread root, as at c5158e0d."""
    src = main._MAIL_FANOUT_SQL
    assert src.count(_MARK_ARM) == 1
    return src.replace(_MARK_ARM, _ROOT_ARM)


async def _purge_root(env, root):
    """The root past MAIL_RETENTION_DAYS, its copies read, and the janitor's real sweep: (a) expires the read
    copies of a message past retention, (b) to (d) purge a message no live delivered copy holds. Returns
    whether the root is gone and the sweep's counts."""
    await env.conn.execute(
        "UPDATE mail_messages SET created_at = NOW() - make_interval(days => $2) WHERE id = $1::uuid",
        root, main.MAIL_RETENTION_DAYS + 1)
    await env.conn.execute("UPDATE mail_recipients SET read_at = NOW() WHERE message_id = $1::uuid", root)
    async with env.sm() as db:
        counts = await main._mail_retention_sweep(db)
        await db.commit()
    gone = not await env.conn.fetchval("SELECT EXISTS (SELECT 1 FROM mail_messages WHERE id = $1::uuid)", root)
    return gone, counts


@pytest.mark.parametrize("mutant", [None, "arm_by_root", "page_by_root"])
def test_a_purged_root_leaves_the_thread_on_the_page_and_out_of_every_other_read(monkeypatch, mutant):
    """FIX1 section 2 a to c, ruling Q8 point 3. A one-year ban; the appeal R; admin A answers with reply all
    (RA: the player and admin B); R is purged by the real retention sweep; B answers RA with reply all (RB: A
    and the player). (a) The player's copy of RB, written during the ban, is 'ban_page' and A's 'delivered'.
    (b) The page lists RB and RA, the root gone. (c) After the ban ends, no read of the player's session (every
    GET mail read, the unread count and the revision) shows RA or RB or names an admin; then A answers RB with
    reply all (RC), written after the ban: the player's copy is 'delivered', ordinary mail (E3), and the unread
    count is 1. No answer carries the mark. MUTANTS: the arm reading the root again ('arm_by_root': RB reaches
    the player 'delivered' and the reads after the ban show it); the page reading the root again
    ('page_by_root': the page is empty)."""
    out = {}

    async def body(env):
        K.world(env)
        K.steam(env), K.seen(env)
        if mutant == "arm_by_root":
            env.mp.setattr(main, "_MAIL_FANOUT_SQL", _root_fanout())
        if mutant == "page_by_root":
            env.mp.setattr(main, "_BAN_APPEAL_ITEMS_FROM_SQL", _ROOT_PAGE)
        a = await K.admin_with_session(env, "Admin Purge A")
        b = await K.admin_with_session(env, "Admin Purge B")
        raws = []
        async with K._client(env) as c:
            p, token = await K.banned(env, c, a.sid, "Purged Root Account", duration_minutes=365 * 24 * 60)
            root = (await K.appeal(c, token, subject="Old appeal", body="The appeal itself")).json()["id"]
            r = await K.reply(c, a, root, body="A answers", all=True)
            raws.append(r.text)
            ra = r.json()["id"]
            out["ra_copy"] = await K.copy_of(env, ra, p.id)
            out["gone"], out["counts"] = await _purge_root(env, root)
            out["ra_kept"] = await env.conn.fetchval(
                "SELECT EXISTS (SELECT 1 FROM mail_messages WHERE id = $1::uuid)", ra)
            r = await K.reply(c, b, ra, body="B answers A", all=True)
            raws.append(r.text)
            out["rb_status"] = r.status_code
            rb = r.json()["id"]
            out["rb_copies"] = {"player": await K.copy_of(env, rb, p.id), "A": await K.copy_of(env, rb, a.id)}
            r = await K.thread(c, token)
            raws.append(r.text)
            out["page"] = [(i["from"], i["body"]) for i in r.json()["items"]]
            r = await c.get(K.ME, headers=K.bh(token))
            raws.append(r.text)
            out["rev"] = r.json()["appeal_rev"]
            await env.conn.execute("UPDATE player_bans SET unbanned_at = NOW() WHERE steam_id = $1", p.sid)
            await K.session(env, p)
            _t, reads = await K.player_reads(c, p, [root, ra, rb])
            raws.extend(t for _s, t in reads.values())
            out["leaks"] = sorted(path for path, (_s, t) in reads.items()
                                  if any(w in t for w in (ra, rb, "A answers", "B answers A", "The appeal itself"))
                                  or _no_admin_in(t, [a, b]))
            out["status"] = json.loads(reads["/api/v1/mail/status"][1])
            r = await K.reply(c, a, rb, body="A after the ban", all=True)
            raws.append(r.text)
            rc = r.json()["id"]
            out["rc_copy"] = await K.copy_of(env, rc, p.id)
            r = await c.get("/api/v1/mail/status", headers=K.sh(p))
            out["status_after"] = r.json()["unread"]
        out["mark_in_answers"] = [t[:200] for t in raws if "appeal_of" in t]
    case(monkeypatch, body, prefix="bmail")
    assert out["gone"] is True and out["ra_kept"] is True and out["counts"][1] >= 1, out
    assert out["ra_copy"] == "ban_page" and out["rb_status"] == 200, out
    assert out["mark_in_answers"] == [], out["mark_in_answers"]
    if mutant == "arm_by_root":
        assert out["rb_copies"]["player"] == "delivered" and out["leaks"] and out["status"]["unread"] == 1, out
        return
    if mutant == "page_by_root":
        assert out["page"] == [] and out["rb_copies"]["player"] == "ban_page", out
        return
    assert out["rb_copies"] == {"player": "ban_page", "A": "delivered"}, out["rb_copies"]          # (a)
    assert out["page"] == [("admin", "B answers A"), ("admin", "A answers")] and out["rev"] == 2, out   # (b)
    assert out["leaks"] == [] and (out["status"]["unread"], out["status"]["revision"]) == (0, ""), out  # (c)
    assert out["rc_copy"] == "delivered" and out["status_after"] == 1, out                             # E3


@pytest.mark.parametrize("form", ["mark", "root_c5158e0d"])
def test_the_mark_decides_no_other_recipients_copy(monkeypatch, form):
    """Ruling Q8 point 4: for every other recipient of a reply in an appeal's thread (an admin with mail_from
    nobody, an admin who received the appeal and was banned after it) the copy is what the fan-out of c5158e0d
    gives (`root_c5158e0d`, its arm reading the root, which stands here), and the appealing player's copy is
    'ban_page' under both forms."""
    out = {}

    async def body(env):
        K.world(env)
        K.steam(env), K.seen(env)
        if form == "root_c5158e0d":
            env.mp.setattr(main, "_MAIL_FANOUT_SQL", _root_fanout())
        a = await K.admin_with_session(env, "Admin Mark A")
        n = await K.admin_with_session(env, "Admin Mark Nobody")
        q = await K.admin_with_session(env, "Admin Mark Banned")
        async with K._client(env) as c:
            p, token = await K.banned(env, c, a.sid, "Mark Account")
            root = (await K.appeal(c, token)).json()["id"]
            await env.conn.execute("UPDATE players SET mail_from = 'nobody' WHERE id = $1", n.id)
            await env.conn.execute(
                "INSERT INTO player_bans (id, steam_id, reason, banned_by_steam_id, banned_at, expires_at)"
                " VALUES (gen_random_uuid(), $1, 'admin banned later', $2, NOW(), NOW() + INTERVAL '1 day')",
                q.sid, a.sid)
            ra = (await K.reply(c, a, root, body="A to everyone", all=True)).json()["id"]
            out["copies"] = {who: await K.copy_of(env, ra, x.id) for who, x in (("player", p), ("nobody", n),
                                                                                 ("banned_admin", q))}
            out["marks"] = sorted((r["kind"], str(r["appeal_of"]) == str(p.id)) for r in await env.conn.fetch(
                "SELECT kind, appeal_of FROM mail_messages WHERE id = ANY($1::uuid[])", [root, ra]))
    case(monkeypatch, body, prefix="bmail")
    assert out["copies"] == {"player": "ban_page", "nobody": "suppressed", "banned_admin": "delivered"}, out
    assert out["marks"] == [("ban_appeal", True), ("direct", True)], out["marks"]


# -- the readers of the mark (ruling Q8 point 2): a census of the source, no database ---------------------------

API_DIR = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
# every top-level holder of the word appeal_of in backend/api (code and SQL text; comments and docstrings are
# not code), with what it does with the mark
MARK_HOLDERS = {
    ("main.py", "_MAIL_FANOUT_SQL"): "reads: the ban_page arm, the mark of the message being written",
    ("main.py", "_mail_write_message"): "writes: the message row's mark, the value its caller passes",
    ("main.py", "_mail_finish_send"): "passes the caller's value to _mail_write_message",
    ("main.py", "_mail_reply_core"): "reads: the parent's mark in the statement that admits the parent",
    ("main.py", "ban_appeal_send"): "writes: the appeal's own mark, its sender's id",
    ("main.py", "_BAN_APPEAL_ITEMS_FROM_SQL"): "reads: the ban page's items and appeal_rev",
    ("models.py", "MailMessage"): "the column's mapping",
}
# the readers of _BAN_APPEAL_ITEMS_FROM_SQL
ITEMS_READERS = {"ban_appeal_thread", "_ban_appeal_rev"}


def _docstrings(tree):
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                out.add(id(first.value))
    return out


def _holders(trees, word="appeal_of"):
    """{(file, top-level name): count} of every top-level statement holding `word` in a string, a name, an
    argument, an attribute or a keyword; docstrings and comments are not counted."""
    found = {}
    for fname, tree in trees.items():
        docs = _docstrings(tree)
        for top in tree.body:
            names = [t.id for t in getattr(top, "targets", []) if isinstance(t, ast.Name)]
            name = names[0] if names else getattr(top, "name", None)
            for node in ast.walk(top):
                hit = ((isinstance(node, ast.Constant) and isinstance(node.value, str) and word in node.value
                        and id(node) not in docs)
                       or (isinstance(node, ast.Name) and node.id == word)
                       or (isinstance(node, ast.arg) and node.arg == word)
                       or (isinstance(node, ast.keyword) and node.arg == word)
                       or (isinstance(node, ast.Attribute) and node.attr == word))
                if hit:
                    found[(fname, name)] = found.get((fname, name), 0) + 1
    return found


_TREES = {}


def _api_trees():
    """Each backend/api module's tree, parsed once per process (main.py is about 90,000 lines)."""
    if not _TREES:
        for p in sorted(glob.glob(os.path.join(API_DIR, "*.py"))):
            _TREES[os.path.basename(p)] = ast.parse(open(p, encoding="utf-8").read())
    return _TREES


@pytest.mark.parametrize("plant", [None, "reader", "answer"])
def test_the_mark_has_its_readers_and_no_answer_carries_it(plant):
    """The holders of appeal_of are MARK_HOLDERS exactly, the items constant is read by the page and appeal_rev
    alone, and no route handler among the holders but the appeal (which writes it) names it; the ban page's
    items are the five keys. PLANTS, each turning it red: a new statement reading the mark; a route answer
    naming it."""
    trees = _api_trees()
    planted = {None: "", "reader": '_PLANTED_SQL = "SELECT appeal_of FROM mail_messages"\n',
               "answer": '@app.get("/api/v1/planted")\nasync def planted_route():\n    return {"appeal_of": None}\n'}
    extra = ast.parse(planted[plant])          # a statement added to main.py
    held = set(_holders(trees)) | {("main.py", name) for (_f, name) in _holders({"main.py": extra})}
    body = trees["main.py"].body + extra.body
    routes = {f.name for f in body if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))
              and any(ast.unparse(d).startswith("app.") for d in f.decorator_list)}
    items_readers = {f.name for top in body for f in ast.walk(top) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))
                     for n in ast.walk(f) if isinstance(n, ast.Name) and n.id == "_BAN_APPEAL_ITEMS_FROM_SQL"}
    route_holders = {name for (fname, name) in held if fname == "main.py" and name in routes}
    ok = (held == set(MARK_HOLDERS) and items_readers == ITEMS_READERS and route_holders == {"ban_appeal_send"}
          and K.ITEM_KEYS == ["id", "from", "subject", "body", "created_at"])
    assert ok is (plant is None), (plant, sorted(held ^ set(MARK_HOLDERS)), items_readers, route_holders)
