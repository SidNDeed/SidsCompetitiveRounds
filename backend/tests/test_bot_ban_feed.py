"""The ban notices in the staff channel: every ban once, in order, over a
failed post and a restart of the bot.

The fake feed answers as get_recent_bans does: the active bans later than the
one named, the oldest first, at most `limit`; all of them when it does not
know the one named."""

import sys
from types import SimpleNamespace

import pytest

import bot_restart_rig as B
import discord_collection_harness as H

if str(H.BACKEND) not in sys.path:
    sys.path.append(str(H.BACKEND))

import bot_memory  # noqa: E402


def ban(n, **kw):
    return {"id": f"ban-{n:04d}", "steam_id": str(n), "reason": "x", "display_name": f"P{n}",
            "banned_at": f"2026-12-{1 + n // 1440:02d}T{n // 60 % 24:02d}:{n % 60:02d}:00+00:00", **kw}


class World:
    def __init__(self, folder, *bans):
        self.folder, self.bans, self.posted, self.refuses = folder, list(bans), [], []
        self.restart()

    async def __call__(self, call):
        assert call.path == "/internal/recent-bans"
        since = call.params.get("since_id")
        known = [b for b in self.bans if b["id"] == since]
        rows = [b for b in self.bans if not known or b["banned_at"] > known[0]["banned_at"]]
        return H.Reply(200, json={"bans": rows[:int(call.params["limit"])]})

    def restart(self):
        world = self

        async def send(embed, allowed_mentions, nonce):
            if world.refuses:
                step = world.refuses.pop(0)
                if step is not None:
                    raise step
            world.posted.append(embed.description.split("`")[1])
        self.channel = channel = SimpleNamespace(send=send)
        self.rig = H.BotRig(
            self, funcs={"poll_new_bans", "_ban_feed_at", "_ban_end_line"},
            assigns={"_last_ban_id_posted", "_ban_poller_initialized", "_BAN_END_LINE_UNREAD"},
            extra={"ADMIN_CHANNEL_ID": 9,
                   "_memory": bot_memory.BotMemory(self.folder, log=lambda line: None, ismount=lambda p: True),
                   "bot": SimpleNamespace(get_channel=lambda cid: channel),
                   "discord": SimpleNamespace(
                       Embed=lambda **kw: SimpleNamespace(**kw),
                       AllowedMentions=SimpleNamespace(none=lambda: "none"),
                       utils=SimpleNamespace(escape_markdown=lambda s, **k: str(s)))})
        return self

    def ticks(self, n=1):
        for _ in range(n):
            H.run(self.rig.ns["poll_new_bans"]())
        return self


def test_the_first_start_posts_no_old_ban_and_then_every_new_one(tmp_path):
    w = World(tmp_path, ban(1), ban(2)).ticks(2)
    assert w.posted == []
    w.bans.append(ban(3))
    assert w.ticks(3).posted == ["3"]


def test_a_ban_made_while_the_bot_was_away_is_posted(tmp_path):
    """Red on the old code: every start went to the newest ban."""
    w = World(tmp_path, ban(1)).ticks(1)
    w.bans += [ban(2), ban(3)]
    assert w.restart().ticks(2).posted == ["2", "3"]
    assert w.restart().ticks(2).posted == ["2", "3"]


def test_the_first_ban_of_all_is_posted(tmp_path):
    """Red on the old code: with nothing to start from it took the first ban
    for the old ones."""
    w = World(tmp_path).ticks(1)
    w.bans.append(ban(1))
    assert w.ticks(2).posted == ["1"]


@pytest.mark.parametrize("restart", [False, True])
def test_a_post_that_failed_is_due_again_and_the_order_stands(tmp_path, restart):
    """Red on the old code: the next one went out and the place passed the
    failed one."""
    w = World(tmp_path, ban(1)).ticks(1)
    w.bans += [ban(2), ban(3)]
    w.refuses = [H._HTTPException(503)]
    assert w.ticks(1).posted == []
    if restart:
        w.restart()
    assert w.ticks(2).posted == ["2", "3"]


def test_a_ban_whose_answer_was_lost_stands_once(tmp_path):
    """Red before the post carried its nonce: ban 2 stood twice."""
    w = World(tmp_path, ban(1)).ticks(1)
    w.bans += [ban(2), ban(3)]
    once = B.Once(w.channel, lose=1)
    assert w.ticks(3).posted == ["2", "3"]
    assert once.nonces[0] == once.nonces[1] != once.nonces[2]


def test_a_row_that_can_never_be_posted_does_not_hold_back_the_next(tmp_path):
    w = World(tmp_path, ban(1)).ticks(1)
    w.bans += [ban(2, banned_at="2026-12-01T00:02:00 noon"), ban(3), ban(4)]
    w.refuses = [H._HTTPException(400)]
    assert w.ticks(2).posted == ["4"]


def test_more_old_bans_than_one_page_are_not_posted_at_the_first_start(tmp_path):
    """Red on the old code: the first start stood at the 50th oldest."""
    w = World(tmp_path, *[ban(n) for n in range(1, 121)]).ticks(3)
    w.bans.append(ban(200))
    assert w.ticks(2).posted == ["200"]


def test_a_place_the_server_does_not_know_any_more_posts_nothing_twice(tmp_path):
    w = World(tmp_path, *[ban(n) for n in range(1, 71)]).ticks(2)
    del w.bans[69]
    w.bans.append(ban(200))
    assert w.ticks(4).posted == ["200"]
