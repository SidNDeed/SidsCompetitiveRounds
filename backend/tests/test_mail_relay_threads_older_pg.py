"""The list a refused Discord reply offers says when it is not the whole list (mail_discord.mail_relay_threads and the bot).

  OL1  five mails: five are listed and nothing is said of older ones;
  OL2  six mails: the five newest, and "older";
  OL3  the bot adds its line only then, and an api that says nothing of older ones reads as before."""
import asyncio
import os
import sys
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, "..", "api"), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from inv_pg import case  # noqa: E402

import mail_discord  # noqa: E402
import test_mail_discord_relay as relay  # noqa: E402  (the bot's functions, lifted)
from mail_watch_kit import mutant, red  # noqa: E402

KEY = "a key of this test"
LINE = "There are older ones too"


async def listed(env):
    a, b = await env.players(2)
    did = "9000000000%s" % b.sid[-7:]
    await env.conn.execute("UPDATE players SET discord_id = $2, mail_discord_relay = true WHERE id = $1", b.id, did)

    async def ask():
        return (await env.ok(lambda db: mail_discord.mail_relay_threads(
            mail_discord._RelayThreadsReq(discord_id=did), KEY, db))).body
    for i in range(5):
        ans = await env.mail(a, [b], subject="mail %d" % i, body="text %d" % i)
        assert ans.status == 200, ans
    first = await ask()
    assert len(first["threads"]) == 5 and first["older"] is False, ("OL1", first)
    assert (await env.mail(a, [b], subject="mail 5", body="text 5")).status == 200
    six = await ask()
    assert six["older"] is True, ("OL2", six)
    assert sorted(t["subject_raw"] for t in six["threads"]) == ["mail %d" % i for i in range(1, 6)], ("OL2", six)


def test_the_listing_says_that_there_are_older_mails(monkeypatch):
    monkeypatch.setitem(mail_discord._BOUND, "internal_key", KEY)
    case(monkeypatch, listed, prefix="mwolder")


MUTANTS = {
    "it-reads-only-five": ("OL2", lambda mp: mp.setattr(
        mail_discord, "_RELAY_THREADS_SQL", mail_discord._RELAY_THREADS_SQL.replace("LIMIT 6", "LIMIT 5"))),
    "it-lists-all-it-read": ("OL2", lambda mp: mutant(
        mp, mail_discord, "mail_relay_threads", [("rows[:RELAY_THREADS_SHOWN]", "rows")])),
    "always-older": ("OL1", lambda mp: mutant(
        mp, mail_discord, "mail_relay_threads", [("len(rows) > RELAY_THREADS_SHOWN", "len(rows) > 0")])),
}


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_each_rule_is_seen(monkeypatch, name):
    tag, plant = MUTANTS[name]
    monkeypatch.setitem(mail_discord._BOUND, "internal_key", KEY)
    plant(monkeypatch)
    with red(tag):
        case(monkeypatch, listed, prefix="mwoldm")


class _Reply:
    status = 200

    def __init__(self, body):
        self.body = body

    async def json(self):
        return self.body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


def _shown(body):
    """What the player reads when the api answered `body`: the bot's own reader and its own message."""
    fn, _posted, _asked, ns = relay._mail_dm()
    ns.update(http_session=types.SimpleNamespace(post=lambda *a, **kw: _Reply(body)), API_SECRET_KEY="k", API_BASE_URL="",
              aiohttp=types.SimpleNamespace(ClientTimeout=lambda total: None))
    exec(relay.ast.unparse(next(n for n in relay.ast.parse(relay.BOT_SRC).body
                                if isinstance(n, relay.ast.ClassDef) and n.name == "_RelayThreads")), ns)
    relay._lift_bot("_relay_threads", ns)
    msg = relay._Msg("hello")
    out = asyncio.new_event_loop().run_until_complete(
        ns["_ask_which_mail"](msg, "hello", discord_id=1, channel=msg.channel, source_message_id=1))
    assert out == "ASK" and len(msg.sent) == 1, ("OL3", out, msg.sent)
    return msg.sent[0]


def test_the_bot_says_so_only_then():
    rows = [relay._thread("SCR-%012d" % i) for i in range(5)]
    assert LINE in _shown({"threads": rows, "older": True}), "OL3"
    assert LINE not in _shown({"threads": rows, "older": False}), "OL3"
    assert LINE not in _shown({"threads": rows}), ("OL3", "an api without the field")
