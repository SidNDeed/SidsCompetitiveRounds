"""The Gambler ping and a read of /series/active that failed.

poll_gambler_pings keeps the series it has pinged for and forgets one when it
is gone from the list. A read that failed is no list: it changes nothing. "Red
on the old code" below: a failed read counted as an empty list, so the next
good one pinged the role again for every open series, and a failed first read
after a start did the same."""

import asyncio
import sys
from types import SimpleNamespace

import pytest

import bot_restart_rig as B
import discord_collection_harness as H

if str(H.BACKEND) not in sys.path:
    sys.path.append(str(H.BACKEND))

import bot_memory  # noqa: E402

FAILED = {
    "refused": H.Reply(503, json={"detail": "starting"}),
    "no answer": asyncio.TimeoutError(),
    "an answer without the list": H.Reply(200, json={"detail": "maintenance"}),
    "a list that is null": H.Reply(200, json={"series": None}),
}


def series(*ids):
    return H.Reply(200, json={"series": [
        {"series_id": i, "p1_name": f"Ann of {i}", "p2_name": f"Bob of {i}", "bets_locked": False} for i in ids]})


class Bot:
    """One process of the bot's own loop; `pings` holds the series it pinged
    the role for, in order. `folder` is the one that outlives the process;
    without it the process remembers on its own."""

    def __init__(self, folder=None):
        self.pings, self.answer = [], None

        self.refuses = []

        async def send(content, **kw):
            if self.refuses:
                raise self.refuses.pop(0)
            self.pings.append(content.split("**")[1].split(" of ")[1])
            return SimpleNamespace(id=1)

        async def api(call):
            assert call.path == "/series/active"
            if isinstance(self.answer, Exception):
                raise self.answer
            return self.answer

        async def nothing(*a, **k):
            return None
        self.channel = channel = SimpleNamespace(guild=SimpleNamespace(roles=[]), send=send)
        role = SimpleNamespace(mention="@role")
        self.rig = H.BotRig(
            api, funcs={"api_get", "poll_gambler_pings", "_md_name"},
            assigns={"_gambler_pinged", "_gambler_seeded", "_GAMBLER_PINGS", "_GAMBLER_LOST_MAX"},
            extra={"bot": SimpleNamespace(get_channel=lambda cid: channel), "LIVE_BETS_CHANNEL_ID": 1,
                   "GAMBLER_ROLE_NAME": "Gambler", "_gambler_signup_checked": True, "_gambler_msg_id": None,
                   "_memory": bot_memory.BotMemory(folder or "none", log=lambda line: None,
                                                   ismount=lambda p: folder is not None),
                   "_ping_startup_wait": nothing, "_ping_after_send": nothing,
                   "_ping_role_resolve": lambda roles, name: ([role], "found"),
                   "_ping_deliverable": lambda roles, ch: "yes",
                   "discord": SimpleNamespace(
                       AllowedMentions=lambda **kw: kw,
                       utils=SimpleNamespace(escape_markdown=lambda s, **k: str(s)))})

    def reads(self, *answers):
        for self.answer in answers:
            H.run(self.rig.ns["poll_gambler_pings"]())
        return self


@pytest.mark.parametrize("failed", sorted(FAILED))
def test_a_failed_read_between_two_good_ones_pings_nobody_again(failed):
    """Red on the old code: "old" and "new" were pinged by the last read."""
    bot = Bot().reads(series("old"), series("old", "new"))
    assert bot.pings == ["new"]
    bot.reads(FAILED[failed], FAILED[failed], series("old", "new"))
    assert bot.pings == ["new"]


@pytest.mark.parametrize("failed", sorted(FAILED))
def test_after_a_failed_first_read_the_first_good_one_only_fills_the_memory(failed):
    """Red on the old code: it pinged for every series that was open."""
    bot = Bot().reads(FAILED[failed], series("a", "b", "c"))
    assert bot.pings == []
    bot.reads(series("a", "b", "c", "d"))
    assert bot.pings == ["d"]


def test_a_series_that_was_missing_from_one_good_read_is_not_pinged_again():
    """A series has its own id and opens once. Red before the store was asked
    at each ping: "old" and "new" were both pinged by the last read."""
    bot = Bot().reads(series("old"), series("old", "new"), series(), series("old", "new"))
    assert bot.pings == ["new"]


def test_an_empty_list_on_the_first_read_is_a_first_read():
    bot = Bot().reads(series(), series("a"))
    assert bot.pings == ["a"]


def test_a_series_that_opened_while_the_bot_was_away_is_pinged_and_no_other(tmp_path):
    """Red on the old code: the first read after a restart filled the memory,
    so "away" was never pinged."""
    assert Bot(tmp_path).reads(series("old"), series("old", "seen")).pings == ["seen"]
    assert Bot(tmp_path).reads(series("old", "seen", "away"), series("old", "seen", "away")).pings == ["away"]
    assert Bot(tmp_path).reads(series("old", "seen", "away")).pings == []


def test_a_ping_that_did_not_go_out_is_due_again_and_a_refused_one_is_not(tmp_path):
    """Red on the old code: the series was marked before the send."""
    bot = Bot(tmp_path).reads(series("a"))
    bot.refuses = [RuntimeError("gateway"), H._HTTPException(429)]
    assert bot.reads(series("a", "b"), series("a", "b")).pings == []
    after = Bot(tmp_path).reads(series("a", "b"))          # stopped before it went out
    assert after.pings == ["b"]
    after.refuses = [H._HTTPException(403)]
    assert after.reads(series("a", "b", "c"), series("a", "b", "c")).pings == ["b"] and after.refuses == []
    assert Bot(tmp_path).reads(series("a", "b", "c")).pings == []


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("lost", [asyncio.TimeoutError, lambda: H._HTTPException(500), lambda: H._HTTPException(503)],
                         ids=["timeout", "500", "503"])
def test_a_ping_whose_answer_is_lost_goes_out_twice_at_most(tmp_path, restart, lost):
    """A timeout does not say whether the role was mentioned, and neither does
    a server error. Without the count it was sent again at every tick."""
    bot = Bot(tmp_path).reads(series("a"))
    bot.refuses = [lost()]
    bot.reads(series("a", "b"))
    if restart:
        bot = Bot(tmp_path)
    bot.refuses = [lost() for _ in range(5)]
    bot.reads(*[series("a", "b")] * 4)
    assert bot.pings == [] and len(bot.refuses) == 4
    bot.refuses = []
    assert bot.reads(series("a", "b"), series("a", "b", "c")).pings == ["c"]
    assert Bot(tmp_path).reads(series("a", "b", "c")).pings == []


def test_the_second_try_of_a_ping_that_stands_is_the_same_message(tmp_path):
    """Red before the ping carried its nonce: the role was mentioned twice."""
    bot = Bot(tmp_path).reads(series("a"))
    once = B.Once(bot.channel, lose=1)
    assert bot.reads(*[series("a", "b")] * 3, series("a", "b", "c")).pings == ["b", "c"]
    assert once.nonces[0] == once.nonces[1] != once.nonces[2] and len(once.nonces) == 3


def test_an_answer_that_says_nothing_was_posted_does_not_count_as_lost(tmp_path):
    """"Too many requests" is Discord's own word that there is no message."""
    bot = Bot(tmp_path).reads(series("a"))
    bot.refuses = [H._HTTPException(429) for _ in range(4)]
    assert bot.reads(*[series("a", "b")] * 5).pings == ["b"]


def test_without_the_folder_a_restart_pings_nobody():
    Bot().reads(series("a"))
    assert Bot().reads(series("a", "b"), series("a", "b")).pings == []


def test_a_series_that_opens_after_a_failed_read_is_pinged_once():
    bot = Bot().reads(series("a"), FAILED["refused"], series("a", "b"), FAILED["refused"], series("a", "b"))
    assert bot.pings == ["b"]
