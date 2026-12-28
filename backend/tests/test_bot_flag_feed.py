"""One flag that cannot be posted does not hold back the flags behind it
(discord_bot.poll_anticheat_flags, lifted from the file)."""
import ast
import asyncio
import copy
import os
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

BOT = Path(os.environ.get("SCR_BOT_SRC") or Path(__file__).resolve().parents[1] / "discord_bot.py")
TREE = ast.parse(BOT.read_text(encoding="utf-8"))


class HTTPException(Exception):
    pass


class Forbidden(HTTPException):
    pass


class NotFound(HTTPException):
    pass


class DiscordServerError(HTTPException):
    pass


class ClientError(Exception):
    pass


class Embed:
    def __init__(self, title=None, description=None, color=None, timestamp=None):
        self.title = title

    def add_field(self, **_k):
        pass


class Pending(dict):
    """The map of posted flags whose ack is still out (bot_memory.KeptIds)."""

    def nonce(self, key):
        return f"nonce of {key}"


class Reply:
    status = 200

    def __init__(self, body):
        self.body = body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_a):
        return False

    async def json(self):
        return self.body


def flag(n, **more):
    return {"id": f"f{n}", "discord_evidence_revision": 1, "flag_reason": f"reason{n}", "auto_invalidated": False,
            "p1_name": "a", "p2_name": "b", "match_id": f"m{n}", "created_at": "2026-12-24T00:00:00Z", **more}


def one_pass(flags, send_fault=None):
    """One pass over `flags`; send_fault(title) may raise. (posted, tried, acked, log)"""
    posted, tried, acked, log = [], [], [], []

    async def send(embed=None, allowed_mentions=None, nonce=None):
        tried.append(embed.title)
        if send_fault:
            send_fault(embed.title)
        posted.append(embed.title)

    async def ack(flag_id, _revision):
        acked.append(flag_id)
        return True
    fn = [n for n in TREE.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "poll_anticheat_flags"]
    assert len(fn) == 1
    fn = copy.deepcopy(fn[0])
    fn.decorator_list = []
    ns = {"asyncio": asyncio, "datetime": datetime, "API_BASE_URL": "http://t", "API_SECRET_KEY": "k",
          "ADMIN_CHANNEL_ID": 1, "http_session": SimpleNamespace(get=lambda *a, **k: Reply({"flags": flags})),
          "aiohttp": SimpleNamespace(ClientTimeout=lambda **k: None, ClientError=ClientError),
          "discord": SimpleNamespace(Embed=Embed, HTTPException=HTTPException, Forbidden=Forbidden, NotFound=NotFound,
                                     DiscordServerError=DiscordServerError,
                                     AllowedMentions=SimpleNamespace(none=lambda: None)),
          "bot": SimpleNamespace(get_channel=lambda _i: SimpleNamespace(send=send)),
          "_flag_posts_pending_ack": Pending(), "_ack_anticheat_flag": ack,
          "_flag_color_and_emoji": lambda reason, auto: (0, "x"), "_escape_md": lambda s, n=0: str(s),
          "_flag_embed_text": lambda s, n: str(s), "_review_flag_line": str,
          "print": lambda *a, **k: log.append(" ".join(map(str, a)))}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), str(BOT), "exec"), ns)
    asyncio.run(asyncio.wait_for(ns["poll_anticheat_flags"](), 5))
    return posted, tried, acked, log


def names(titles):
    return [t.split("`")[1] for t in titles]


def test_a_flag_with_a_date_that_does_not_parse_is_skipped():
    posted, _tried, acked, log = one_pass([flag(1, created_at="no date"), flag(2), flag(3)])
    assert names(posted) == ["reason2", "reason3"]
    assert acked == ["f2", "f3"], "the skipped flag must stay unacknowledged"
    assert [ln for ln in log if "f1" in ln and "ValueError" in ln]


def test_a_flag_that_discord_refuses_is_skipped():
    def fault(title):
        if "reason1" in title:
            raise HTTPException("400 Bad Request")
    posted, _tried, acked, _log = one_pass([flag(1), flag(2)], fault)
    assert names(posted) == ["reason2"] and acked == ["f2"]


@pytest.mark.parametrize("error", [Forbidden, NotFound, DiscordServerError, ClientError, asyncio.TimeoutError])
def test_a_channel_or_connection_fault_ends_the_pass(error):
    def fault(_title):
        raise error("no")
    posted, tried, acked, _log = one_pass([flag(1), flag(2)], fault)
    assert (posted, names(tried), acked) == ([], ["reason1"], [])
