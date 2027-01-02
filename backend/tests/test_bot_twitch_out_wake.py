"""A chat line that comes while the Twitch copy reads its feed is read at once.

The feed answers with what stood there when it was asked. A line sent a moment
later is not on that page; its signal (discord_bot._twitch_out_wake) stays set,
so the loop reads again without the idle time. The signal is therefore taken
back BEFORE the read, never behind it. The planted change takes it back behind
the read too, and the same scene then waits the idle time out.
"""
import ast
import asyncio
import os
import sys
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import test_bot_twitch_out_idle as idle  # noqa: E402

AT_ONCE = "the line that came while the feed was read waits the idle time"
READ = "            backoff = 2\n            # R1 M2: lockdown pauses the mirror OUTRIGHT"


async def a_line_comes_meanwhile():
    """The place of each read. The first page is empty; the line is written while it is under way."""
    line = {"id": 11, "message": "hello", "source": "ingame"}
    pages = [[], [line]]
    fn, seen, ns = idle.outbound(pages)
    read = ns["http_session"].get

    def get(*a, **k):
        if not seen.reads:
            seen.wake.set()
        return read(*a, **k)
    ns["http_session"] = SimpleNamespace(get=get)
    await idle.let_run(fn, [])
    return seen.reads, seen.sent


def test_a_line_that_comes_while_the_feed_is_read_is_read_at_once():
    reads, sent = asyncio.run(a_line_comes_meanwhile())
    assert (reads[:2], sent) == ([10, 10], ["hello"]), (AT_ONCE, reads, sent)


def test_mutant_the_signal_taken_back_behind_the_read_is_red(monkeypatch):
    text = idle.BOT.read_text(encoding="utf-8")
    assert text.count(READ) == 1
    monkeypatch.setattr(idle, "TREE", ast.parse(text.replace(READ, "            _twitch_out_wake.clear()\n" + READ)))
    assert asyncio.run(a_line_comes_meanwhile()) == ([10], []), "the mutant is not red"
