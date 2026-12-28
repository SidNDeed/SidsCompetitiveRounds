"""A later line of a mail spam case takes nothing away from its evidence, on PostgreSQL.

  SE1  a second line of the day that has no text and two counts of 0 keeps the subject, the text, the message and the counts;
  SE2  what a later line does say is written: the new count, the later text, one more hit."""
import json
import os
import sys
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, "..", "api"), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from inv_pg import case  # noqa: E402

import main  # noqa: E402
from mail_watch_kit import mutant, red  # noqa: E402

STRIP = "WHERE e.v NOT IN (CAST('null' AS jsonb), CAST('0' AS jsonb))"


async def spam_case(env):
    a = await env.player()
    sender = {"id": a.id, "steam_id": a.sid, "display_name": a.name}
    mid = uuid.uuid4()

    async def line(**kw):
        async with env.sm() as db:
            await main._mail_spam_case(db, sender, **{"message_id": None, "subject": None, "body": None, "same_body": 0,
                                                      "bulk_hour": 0, "censor_hits": 0, **kw})
            await db.commit()
        rows = await env.conn.fetch("SELECT evidence::text AS evidence FROM moderation_cases WHERE kind = 'mail_spam'")
        assert len(rows) == 1, "SE1 one case a day"
        return json.loads(rows[0]["evidence"])
    await env.conn.execute(
        "INSERT INTO mail_messages (id, sender_id, kind, thread_id, subject, body, idempotency_key, via)"
        " VALUES ($1, $2, 'direct', $1, 'offer', 'the text', gen_random_uuid(), 'game')", mid, a.id)
    first = await line(message_id=mid, subject="offer", body="the text", same_body=5, bulk_hour=3)
    then = await line(censor_hits=3)
    held = ("latest_subject", "latest_body", "latest_message_id", "same_body_day", "bulk_hour")
    assert [then[k] for k in held] == [first[k] for k in held], ("SE1", [then.get(k) for k in held])
    assert (then["censor_hits_day"], then["hits"]) == (3, 2), ("SE2", then["censor_hits_day"], then["hits"])
    last = await line(subject="another", body="b", same_body=6)
    assert (last["latest_subject"], last["same_body_day"], last["hits"]) == ("another", 6, 3), ("SE2", last["latest_subject"])


MUTANTS = {
    "a-null-takes-it-away": ("SE1", lambda mp: mutant(
        mp, main, "_mail_open_case", [(STRIP, "WHERE e.v <> CAST('0' AS jsonb)")])),
    "a-zero-takes-it-away": ("SE1", lambda mp: mutant(
        mp, main, "_mail_open_case", [(STRIP, "WHERE e.v <> CAST('null' AS jsonb)")])),
    "nothing-is-added": ("SE2", lambda mp: mutant(mp, main, "_mail_open_case", [(STRIP, "WHERE false")])),
}


def test_a_later_line_adds(monkeypatch):
    case(monkeypatch, spam_case, prefix="mwspam")


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_each_rule_is_seen(monkeypatch, name):
    tag, plant = MUTANTS[name]
    plant(monkeypatch)
    with red(tag):
        case(monkeypatch, spam_case, prefix="mwspamm")
