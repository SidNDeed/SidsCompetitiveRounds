"""BAN-MAIL-1 on PostgreSQL: who gets an appeal, what reaches the banned reader, and what never does
(RULING-BAN-MAIL-T0 section 3 and section 5, M3).

Step 5: every live admin gets the appeal as an ordinary delivered copy (GET /api/v1/mail/inbox shows it, kind
ban_appeal), whatever the admin's mail_from and blocks; not an admin under an active ban, not a deleted admin's
row, not the sender. The inbox revision moves for each copy. One #scr-admin post per appeal, to
MAIL_ADMIN_CHANNEL_ID, holding the plain name and no id; a failing post leaves the appeal sent.

CF_TEST_PG_DSN names the lane database (cf_pg.require_live_pg).
"""
import os
import sys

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


def test_the_appeal_skips_the_sender_who_is_an_admin_and_a_failing_post_leaves_it_sent(monkeypatch):
    out = {}

    async def body(env):
        K.world(env)
        K.steam(env), K.seen(env)
        a1 = await K.admin_with_session(env, "Admin Keeper")
        a2 = await K.admin_with_session(env, "Admin Appealing")
        async with K._client(env) as c:
            await K._ban(c, a1.sid, a2.sid)
            r = await K.mint(c, a2.sid)
            token = r.json()["ban_token"]
            real = main._mail_discord_safe

            def broken(s, limit, **kw):
                if limit == main.BAN_APPEAL_DISCORD_BODY:
                    raise RuntimeError("the post's text fails")
                return real(s, limit, **kw)
            env.mp.setattr(main, "_mail_discord_safe", broken)
            r = await K.appeal(c, token)
            out["sent"] = r.status_code
            mid = r.json().get("id")
            out["copies"] = [x["recipient_id"] for x in await env.conn.fetch(
                "SELECT recipient_id FROM mail_recipients WHERE message_id = $1::uuid", mid)]
            out["posts"] = await env.conn.fetchval("SELECT count(*) FROM pending_channel_posts")
            out["ids"] = (a1.id, a2.id)
    case(monkeypatch, body, prefix="bmail")
    keeper, appealing = out["ids"]
    assert out["sent"] == 200 and out["copies"] == [keeper] and out["posts"] == 0, out
