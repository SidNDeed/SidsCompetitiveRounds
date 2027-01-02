""""Too many requests" from Twitch is a wait, not a verdict.

A moderation action and a chat line that met a 429 were given up as refused; a
purge of many lines lost some of them that way. A 429 (and a 5xx that names a
time) is waited out as long as the answer says, and the action is asked for
again; only a real refusal ends it, or 40 failed tries of the bot's own.

Red on the old code: every row that answers 429."""

import json
import time
from types import SimpleNamespace

import pytest

import discord_collection_harness as H

FUNCS = {"_twitch_wait_left", "_twitch_note_wait", "_twitch_verdict", "_twitch_helix", "_twitch_send_chat",
         "_ack_mod_actions", "_do_twitch_action", "poll_chat_mod_actions"}
ASSIGNS = {"_TWITCH_WAIT_DEFAULT_S", "_TWITCH_WAIT_MAX_S", "_twitch_wait_until", "seen_mod_actions",
           "_MOD_ACTION_TRIES", "_mod_action_tries", "_twitch_say_due", "_twitch_out_dropped"}
KINDS = {
    "twitch_delete": {"mirror_id": "m1"},
    "twitch_ban": {"user_id": "7"},
    "twitch_unban": {"user_id": "7"},
    "twitch_settings": {"emote_only": True},
}


class World:
    """The api's list of open actions and Twitch, which answers from a list
    (204 when it is empty). `asked` holds the time of each request to Twitch."""

    def __init__(self, *actions):
        self.open = [{"id": i + 1, "kind": kind, "payload": json.dumps(payload), "attempts": 0}
                     for i, (kind, payload) in enumerate(actions)]
        self.answers, self.asked, self.done, self.refused = [], [], [], []

        async def token(force=False):
            return "t"
        self.rig = H.BotRig(self, funcs=FUNCS, assigns=ASSIGNS, extra={
            "TWITCH_BRIDGE_CLIENT_ID": "c", "_twitch_access_token": token, "_twitch_creds_present": lambda: True,
            "_TwitchAuthError": type("_TwitchAuthError", (Exception,), {}),
            "_twitch_ids": {"sender_id": "1", "sender_login": "me", "broadcaster_id": "2"},
            "_tw_session": lambda: SimpleNamespace(
                request=lambda method, url, **kw: H._Call(self.rig, method, url, kw))})

    async def __call__(self, call):
        if call.path.startswith("https://api.twitch.tv/"):
            self.asked.append(call.t_start)
            return self.answers.pop(0) if self.answers else H.Reply(204)
        if call.path.endswith("/ack"):
            (self.refused if call.payload["undeliverable"] else self.done).extend(call.payload["action_ids"])
            self.open = [a for a in self.open if a["id"] not in call.payload["action_ids"]]
            return H.Reply(200, json={"status": "ok"})
        assert call.path == "/internal/chat/mod-actions"
        rows = [dict(a) for a in self.open]
        for a in self.open:
            a["attempts"] += 1             # the server counts fetches
        return H.Reply(200, json={"actions": rows})

    def polls(self, n=1, every=15.0):
        for _ in range(n):
            H.run(self.rig.ns["poll_chat_mod_actions"]())
            self.rig.clock.advance(every)
        return self


def too_many(**headers):
    return H.Reply(429, headers={k.replace("_", "-"): str(v) for k, v in headers.items()}, json={"status": 429})


@pytest.mark.parametrize("kind", sorted(KINDS))
def test_a_429_is_waited_out_and_then_the_action_is_done(kind):
    w = World((kind, KINDS[kind]))
    w.answers = [too_many(Retry_After=40)]
    w.polls(3)
    assert len(w.asked) == 1 and w.refused == [] and w.done == []     # 0, 15 and 30 s: the wait stands
    w.polls(1)
    assert len(w.asked) == 2 and w.asked[1] - w.asked[0] >= 40
    assert w.done == [1] and w.refused == []


def test_one_429_holds_back_the_whole_page_and_loses_none_of_it():
    """A purge: many deletions, the limit reached in the middle."""
    w = World(*[("twitch_delete", {"mirror_id": f"m{i}"}) for i in range(6)])
    w.answers = [H.Reply(204), H.Reply(204), too_many(Retry_After=20)]
    w.polls(1)
    assert len(w.asked) == 3 and w.done == [1, 2]
    w.polls(3)
    assert sorted(w.done) == [1, 2, 3, 4, 5, 6] and w.refused == []


def test_the_time_twitch_names_as_a_clock_time_is_kept_too():
    w = World(("twitch_delete", {"mirror_id": "m1"}))
    w.answers = [too_many(Ratelimit_Reset=int(time.time()) + 61)]
    w.polls(4)
    assert len(w.asked) == 1
    w.polls(2)
    assert len(w.asked) == 2 and w.done == [1]


def test_a_429_that_names_no_time_waits_the_default():
    w = World(("twitch_delete", {"mirror_id": "m1"}))
    w.answers = [too_many()]
    w.polls(2)
    assert len(w.asked) == 1
    w.polls(2)
    assert w.done == [1]


def test_a_5xx_is_tried_again_and_waits_when_it_names_a_time():
    w = World(("twitch_ban", {"user_id": "7"}))
    w.answers = [H.Reply(502, headers={"Ratelimit-Reset": str(int(time.time()) + 500)}),
                 H.Reply(503, headers={"Retry-After": "50"})]
    w.polls(2)
    assert len(w.asked) == 2                       # a plain 5xx: the next tick
    w.polls(3)
    assert len(w.asked) == 2 and w.done == []      # the named time stands
    w.polls(1)
    assert w.done == [1] and w.refused == []


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_a_refusal_is_final(status):
    w = World(("twitch_delete", {"mirror_id": "m1"}))
    w.answers = [H.Reply(status, json={}), H.Reply(status, json={})]
    w.polls(2)
    assert w.refused == [1] and w.done == []


def test_a_long_wait_does_not_use_up_the_tries():
    """Red on the old code: the server's count of fetches ended the action."""
    w = World(("twitch_delete", {"mirror_id": "m1"}))
    w.answers = [too_many(Retry_After=800)]
    w.polls(50)
    assert w.open[0]["attempts"] == 50 and w.refused == []
    w.answers = [H.Reply(500)]
    w.polls(6)
    assert w.done == [1] and w.refused == []


def test_an_action_that_keeps_failing_is_still_given_up():
    w = World(("twitch_delete", {"mirror_id": "m1"}))
    w.answers = [H.Reply(500) for _ in range(60)]
    w.polls(40)
    assert w.refused == []
    w.polls(1)
    assert w.refused == [1]


def test_an_announcement_is_said_once_and_a_429_does_not_lose_it():
    w = World(("twitch_say", {"text": "chat is locked"}))
    w.answers = [too_many(Retry_After=20)]
    w.polls(2)
    assert w.done == [1] and len(w.asked) == 1     # acked before the send, which Twitch did not take
    w.answers = [H.Reply(200, json={"data": [{"is_sent": True, "message_id": "x"}]})]
    w.polls(3)
    assert len(w.asked) == 2


def test_a_chat_line_that_met_a_429_is_kept_and_a_refused_one_is_not():
    w = World()
    send = w.rig.ns["_twitch_send_chat"]
    w.answers = [H.Reply(400, json={}), too_many(Retry_After=20)]
    assert H.run(send("a")) == ("dropped", "")
    assert H.run(send("b")) == ("wait", "")
    assert H.run(send("b")) == ("wait", "") and len(w.asked) == 2    # nothing is sent while the wait stands
