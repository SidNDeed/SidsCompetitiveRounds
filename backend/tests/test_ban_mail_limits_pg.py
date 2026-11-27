"""BAN-MAIL-1 on PostgreSQL: the limits (RULING-BAN-MAIL-T0 section 5, M4).

The appeal: one per 10 minutes and five per day, counted on the sender's own ban_appeal rows under the sender
lock; 429 with detail {error: appeal_rate_limited, retry_after} and a Retry-After header. Two sends of one
account at once: one message (the sender lock). A retried key sends once (the derived key, the texts
compared); the same key with another text is 400 idempotency_key_reused; one account's key is not another's.
The mint: 60 s from the last successful mint (test_ban_mail_contract_pg).

CF_TEST_PG_DSN names the lane database (cf_pg.require_live_pg).
"""
import asyncio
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


def _count(env, pid):
    return env.conn.fetchval("SELECT count(*) FROM mail_messages WHERE sender_id = $1 AND kind = 'ban_appeal'", pid)


def test_ten_minutes_then_five_a_day(monkeypatch):
    out = {}

    async def body(env):
        K.world(env)
        K.steam(env), K.seen(env)
        admin = await K._admin(env)
        async with K._client(env) as c:
            p, token = await K.banned(env, c, admin, "Limit Account")
            out["first"] = (await K.appeal(c, token)).status_code
            r = await K.appeal(c, token)
            out["spaced"] = (r.status_code, K.detail(r), r.headers.get("retry-after"))
            for n in range(4):
                await K.age_appeals(env, p.id, 11)
                out["more%d" % n] = (await K.appeal(c, token)).status_code
            await K.age_appeals(env, p.id, 11)
            r = await K.appeal(c, token)
            out["day"] = (r.status_code, K.detail(r), r.headers.get("retry-after"))
            out["n"] = await _count(env, p.id)
    case(monkeypatch, body, prefix="bmail")
    assert out["first"] == 200 and [out["more%d" % n] for n in range(4)] == [200] * 4, out
    st, det, ra = out["spaced"]
    assert st == 429 and det["error"] == "appeal_rate_limited" and 500 < det["retry_after"] <= 600, out["spaced"]
    assert ra == str(det["retry_after"])
    st, det, ra = out["day"]
    # five within the day: the wait is the oldest's day end, longer than the spacing
    assert st == 429 and det["error"] == "appeal_rate_limited" and det["retry_after"] > 600, out["day"]
    assert ra == str(det["retry_after"]) and out["n"] == 5


def test_two_sends_at_once_write_one_message(monkeypatch):
    """Two appeals of one account with two keys, on two connections at once: the sender lock serialises them,
    the second counts the first, one 200 and one 429. With one key: one message and both answers its id."""
    out = {}

    async def body(env):
        K.world(env)
        K.steam(env), K.seen(env)
        admin = await K._admin(env)
        async with K._client(env) as c:
            p, token = await K.banned(env, c, admin, "Race Account")
            two = await asyncio.gather(K.appeal(c, token, body="first text"), K.appeal(c, token, body="other text"))
            out["two"] = sorted(r.status_code for r in two)
            out["n_two"] = await _count(env, p.id)
            await K.age_appeals(env, p.id, 11)
            key = K.new_key()
            same = await asyncio.gather(K.appeal(c, token, key=key), K.appeal(c, token, key=key))
            out["same"] = [(r.status_code, r.json().get("id")) for r in same]
            out["n_same"] = await _count(env, p.id)
    case(monkeypatch, body, prefix="bmail")
    assert out["two"] == [200, 429] and out["n_two"] == 1, out
    (s1, i1), (s2, i2) = out["same"]
    assert s1 == s2 == 200 and i1 == i2 and out["n_same"] == 2, out


def test_a_retried_key_sends_once_and_another_text_under_it_is_refused(monkeypatch):
    out = {}

    async def body(env):
        K.world(env)
        K.steam(env), K.seen(env)
        admin = await K._admin(env)
        async with K._client(env) as c:
            p, token = await K.banned(env, c, admin, "Retry Account")
            q, qtoken = await K.banned(env, c, admin, "Other Account")
            key = K.new_key()
            first = await K.appeal(c, token, key=key)
            again = await K.appeal(c, token, key=key)              # inside the spacing: the replay answers
            other = await K.appeal(c, token, key=key, body="another text")
            theirs = await K.appeal(c, qtoken, key=key)            # another account's key space
            out["answers"] = [(r.status_code, K.detail(r) if r.status_code != 200 else r.json()["id"])
                              for r in (first, again, other, theirs)]
            out["n"] = (await _count(env, p.id), await _count(env, q.id))
            out["keys"] = [r["idempotency_key"].hex for r in await env.conn.fetch(
                "SELECT idempotency_key FROM mail_messages WHERE kind = 'ban_appeal'")]
            out["posts"] = await env.conn.fetchval("SELECT count(*) FROM pending_channel_posts"
                                                   " WHERE channel_id = $1", main.MAIL_ADMIN_CHANNEL_ID)
    case(monkeypatch, body, prefix="bmail")
    (s1, id1), (s2, id2), (s3, d3), (s4, id4) = out["answers"]
    assert s1 == s2 == 200 and id1 == id2, out["answers"]
    assert (s3, d3) == (400, "idempotency_key_reused") and s4 == 200 and id4 != id1, out["answers"]
    assert out["n"] == (1, 1) and out["posts"] == 2, out
    assert len(set(out["keys"])) == 2 and all(k[12] == "0" for k in out["keys"]), out["keys"]   # the reserved space
