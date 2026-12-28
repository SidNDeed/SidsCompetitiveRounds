"""The number by which the ban page knows that its messages are others, on PostgreSQL. The client compares it for a change only.

  RV1  one message ages out and one arrives: another number, though they are as many as before;
  RV2  a message whose send began before the newest one's and ended after it arrives: another number;
  RV3  nothing came or went: the same number; no message at all: 0."""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, "..", "api"), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from inv_pg import case  # noqa: E402

import ban_mail_kit as K  # noqa: E402
import main  # noqa: E402
from mail_watch_kit import red  # noqa: E402

NEWEST = "CAST(EXTRACT(EPOCH FROM MAX(m.created_at)) * 1000000 AS BIGINT) + COUNT(*)"


async def revisions(env):
    K.world(env)
    K.steam(env), K.seen(env)
    admin = await K.admin_with_session(env, "Revision Admin")
    async with K._client(env) as c:
        p, token = await K.banned(env, c, admin.sid, "Revision Account")

        async def rev():
            r = await c.get(K.ME, headers=K.bh(token))
            assert r.status_code == 200, (r.status_code, r.text)
            return r.json()["appeal_rev"]

        async def reply():
            r = await K.reply(c, admin, first)
            assert r.status_code == 200, (r.status_code, r.text)
            return r.json()["id"]

        assert await rev() == 0, ("RV3", "none", await rev())
        first = (await K.appeal(c, token)).json()["id"]
        one = await rev()
        assert one and await rev() == one, ("RV3", one)
        second = await reply()
        await env.conn.execute("UPDATE mail_messages SET created_at = (SELECT created_at FROM mail_messages WHERE id = $2::uuid)"
                               " - INTERVAL '1 second' WHERE id = $1::uuid", second, first)
        two = await rev()
        assert two != one, ("RV2", one, two)
        await env.conn.execute("UPDATE mail_messages SET created_at = created_at - make_interval(days => $2)"
                               " WHERE id = $1::uuid", second, main.MAIL_RETENTION_DAYS + 1)
        await reply()
        assert len((await K.thread(c, token)).json()["items"]) == 2, "one went and one came"
        assert await rev() != two, ("RV1", two)


MUTANTS = {"their-number": ("RV1", "COUNT(*)"), "the-newest-ones-time": ("RV2", NEWEST.replace(" + COUNT(*)", ""))}


def test_the_revision_is_another_when_the_messages_are(monkeypatch):
    case(monkeypatch, revisions, prefix="mwrev")


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_each_half_is_seen(monkeypatch, name):
    tag, new = MUTANTS[name]
    seen = {}

    async def body(env):
        with env.rewriting(NEWEST, new) as hits:
            seen["hits"] = hits
            await revisions(env)
    with red(tag):
        case(monkeypatch, body, prefix="mwrevm")
    assert seen["hits"], name
