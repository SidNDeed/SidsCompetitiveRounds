"""The queues the api hands the bot, over a restart: a row that went out is not
sent again because its ack did not land.

The api hands a row out until it is acked. The LFP pings, the tournament
notices and the pending direct messages are acked once, after a page of up to
twenty: a bot that was stopped before that ack, or whose ack was not answered,
pinged the role and wrote the players once more for every row of the page. The
channel posts, the stream posts and the flags are acked one by one: there it
was one post. The rows that went out are now kept in the bot's store until
their ack lands."""

from types import SimpleNamespace

import pytest

import bot_restart_rig as B
import discord_collection_harness as H

CHANNEL = 4711


class Mentions:
    def __init__(self, **kw):
        self.kw = kw

    @classmethod
    def none(cls):
        return cls()


class Message:
    def __init__(self, channel, mid, content):
        self.channel, self.id, self.content, self.edits = channel, mid, content, 0

    async def edit(self, *, content=None, **kw):
        self.content, self.edits = content, self.edits + 1

    async def delete(self):
        self.channel.messages.remove(self)


class Channel(B.Channel):
    """`sent` is every send there was, `messages` what stands there now."""
    guild = None                        # no server's roles: a ping names its role as text

    def __init__(self, cid):
        super().__init__(cid)
        self.messages = []

    async def send(self, content=None, **kw):
        sent = await super().send(content, **kw)
        self.messages.append(Message(self, sent.id, content))
        self.last_message_id = sent.id
        return self.messages[-1]

    async def fetch_message(self, mid):
        for message in self.messages:
            if message.id == mid:
                return message
        raise B.NotFound(mid)


async def _nothing(*a, **kw):
    return None


class Queue:
    """One queue: its loop, its section of the store, the paths and names of
    its feed and its ack, and `page`: the rows one tick sends before its ack
    when that ack does not land."""
    page = 3

    @classmethod
    def land(cls, world, call):
        """The api takes the ack: the rows leave the feed."""
        world.acked += call.payload[cls.ids]
        return {"acked": len(call.payload[cls.ids])}


class Pings(Queue):
    """The LFP role pings: posts in one channel."""
    loop, section, sent = "poll_lfp_pings", "lfp-pings", True
    feed, field = "/internal/lfp-pings?kinds=casual", "pings"
    ack, ids = "/internal/lfp-pings/ack", "ping_ids"
    funcs, assigns = {loop, "_ack_lfp_pings"}, {"_lfp_seen_ids"}

    @staticmethod
    def row(n, **kw):
        return {"ping_id": f"p{n}", "discord_id": str(100 + n), "display_name": f"Player {n}", "modes": "1v1",
                "expires_minutes": 60, "expires_unix": 1, "message": "", **kw}

    @staticmethod
    def key(row):
        return row["ping_id"]


class Notices(Queue):
    """The tournament notices: direct messages."""
    loop, section, sent = "poll_tournament_notices", "tournament-notices", True
    feed, field = "/internal/tournament-notices?unnotified=true", "notices"
    ack, ids = "/internal/tournament-notices/ack", "notice_ids"
    funcs, assigns = {loop, "_ack_tournament_notices"}, {"_tavail_seen_notice_ids", "_tavail_held",
                                                         "_TMATCH_NOTICE_KINDS"}

    @staticmethod
    def row(n, **kw):
        return {"notice_id": f"n{n}", "notice_type": "match_won_waiting", "discord_id": str(100 + n),
                "tournament_id": "t1", "steam_id": f"s{n}", "payload": {"match_id": f"m{n}"}, **kw}

    @staticmethod
    def key(row):
        return row["notice_id"]


class Messages(Queue):
    """The pending direct messages."""
    loop, section, sent = "poll_pending_dms", "pending-dms", False
    feed, field = "/internal/pending-dms", "dms"
    ack, ids = "/internal/pending-dms/ack", "dm_ids"
    funcs, assigns = {loop, "_ack_pending_dms", "_dm_still_live"}, {"_pdm_seen"}

    @staticmethod
    def row(n, **kw):
        return {"dm_id": f"d{n}", "discord_id": str(100 + n), "content": f"text {n}", "claim": "c",
                "attempts": 0, **kw}

    @staticmethod
    def key(row):
        return row["dm_id"]


class Posts(Queue):
    """The channel posts. A row is acked at the revision the ack names; one
    that is behind its row is answered "stale", and the row stays, posted."""
    page = 1                            # a post whose ack failed holds back the channel's later ones
    loop, section = "poll_channel_posts", "channel-posts"
    feed, field, ack = "/internal/channel-posts/pending?revisions=true", "posts", "/internal/channel-posts/ack"
    funcs = {loop, "_modcase_parse", "_channel_post_ack_params", "_adopt_channel_post_message",
             "_release_channel_post_claim", "api_post"}
    assigns = {"MODCASE_MARKER", "_channel_post_sent", "_CHANNEL_POST_MAX_RENDERS"}

    @staticmethod
    def row(n, **kw):
        return {"id": n, "channel_id": str(CHANNEL), "content": f"text {n}", "revision": 1, "posted_revision": None,
                "posted_at": None, "message_id": None, "claim_token": "t", **kw}

    @staticmethod
    def key(row):
        return row["id"]

    @classmethod
    def land(cls, world, call):
        if call.params.get("release"):
            return {"status": "acked"}
        row = next(r for r in world.rows if r["id"] == call.params["post_id"])
        row.update(posted_at="then", posted_revision=call.params["revision"], message_id=call.params["message_id"])
        if row["posted_revision"] < row["revision"]:
            return {"status": "stale", "revision": row["revision"], "content": row["content"]}
        world.acked.append(row["id"])
        return {"status": "acked"}


class Streams(Queue):
    """The living posts of a stream."""
    page = 1                            # one stream, one living post at the channel's end
    loop, section = "poll_stream_posts", "stream-posts"
    feed, field, ack = "/internal/stream-posts/pending", "posts", "/internal/stream-posts/ack"
    funcs, assigns = {loop, "api_post"}, {"_stream_post_msg_ids"}

    @staticmethod
    def row(n, **kw):
        return {"post_key": f"k{n}", "channel_id": str(CHANNEL), "content": f"text {n}", "revision": 1,
                "posted_revision": None, "finalized": False, "message_id": None, "youtube_vod_url": None, **kw}

    @staticmethod
    def key(row):
        return row["post_key"]

    @classmethod
    def land(cls, world, call):
        row = next(r for r in world.rows if r["post_key"] == call.params["post_key"])
        row.update(posted_revision=call.params["revision"], message_id=call.params["message_id"])
        world.acked.append(row["post_key"])
        return {"status": "acked"}


class Flags(Queue):
    """The flags the admin channel gets."""
    page = 1                            # an ack that failed ends the tick
    loop, section = "poll_anticheat_flags", "flag-posts"
    feed, field, ack = "/internal/recent-flags", "flags", "/internal/recent-flags/ack"
    funcs, assigns = {loop, "_ack_anticheat_flag"}, {"_flag_posts_pending_ack"}

    @staticmethod
    def row(n, **kw):
        return {"id": f"f{n}", "flag_reason": "r", "auto_invalidated": False, "p1_name": "A", "p2_name": "B",
                "match_id": f"m{n}", "discord_evidence_revision": 1, **kw}

    @staticmethod
    def key(row):
        return row["id"]

    @classmethod
    def land(cls, world, call):
        world.acked.append(call.params["flag_id"])
        return {"status": "acknowledged"}


class World:
    """What outlives the bot: the api's rows, Discord, the folder of the store.
    `trouble` says what the next acks do instead of landing: "stop" ends the
    process before the api hears it, a number is the status it answers."""

    def __init__(self, folder, queue, rows):
        self.folder, self.queue, self.rows = folder, queue, rows
        self.channel = Channel(CHANNEL)
        self.bot = B.Bot([], [self.channel])
        self.acked, self.trouble = [], []

    async def __call__(self, call):
        q = self.queue
        if call.method == "GET" and call.path == q.feed:
            return H.Reply(200, json={q.field: [r for r in self.rows if q.key(r) not in self.acked]})
        if call.method == "GET" and call.path.endswith("/cancelled"):
            return H.Reply(200, json={"cancelled": False})
        assert call.method == "POST" and call.path == q.ack, f"unexpected {call.method} {call.path}"
        step = self.trouble.pop(0) if self.trouble else 200
        if step == "stop":
            raise B.Killed("before the api hears the ack")
        return H.Reply(step, json=q.land(self, call) if step == 200 else {"detail": "starting"})

    def process(self, **extra):
        memory, funcs = B.Memory(self.folder), self.queue.funcs | {"api_get"}
        rig = B.bot_process(self.bot, self, memory, funcs=funcs, assigns=self.queue.assigns, extra={
            "KeptIds": B.bot_memory.KeptIds, "QUEUE_BEACON_CHANNEL_ID": CHANNEL, "ADMIN_CHANNEL_ID": CHANNEL,
            "_flag_color_and_emoji": lambda reason, invalidated: (0, "!"), "_flag_embed_text": lambda text, n: str(text),
            "_review_flag_line": str, "LFP_ROLE_NAME": "Role", "LFP_CASUAL_ROLE_NAME": "Casual role",
            "_ping_startup_wait": _nothing, "_ping_after_send": _nothing, "_ping_deliverable": lambda roles, ch: "no",
            "_ping_role_resolve": lambda roles, name: ([], "absent"),
            "_tmatch_notice_message": lambda kind, row, payload: (f"{kind} {payload['match_id']}", None),
            "discord": SimpleNamespace(AllowedMentions=Mentions, NotFound=B.NotFound, Forbidden=B.Forbidden,
                                       HTTPException=B.Forbidden, Embed=B.Embed,
                                       DiscordServerError=type("DiscordServerError", (Exception,), {}),
                                       utils=SimpleNamespace(escape_markdown=lambda s, **k: str(s))),
            "aiohttp": SimpleNamespace(ClientTimeout=lambda total=None, **k: SimpleNamespace(total=total),
                                       ClientError=type("ClientError", (Exception,), {})), **extra})
        assert all(name in rig.ns for name in self.queue.funcs | self.queue.assigns)
        return rig

    def tick(self, rig):
        """One round; True when the process was stopped in it."""
        return B.tick(rig, self.queue.loop)

    def out(self):
        """How many posts and direct messages Discord has."""
        return len(self.channel.sent) + len(self.bot.dms)

    def kept(self):
        return B.Memory(self.folder).items(self.queue.section)


PAGES = [Pings, Notices, Messages]      # acked once, after the page
QUEUES = PAGES + [Posts, Streams, Flags]


def world(folder, queue, n=None):
    return World(folder, queue, [queue.row(i) for i in range(1, (n or queue.page) + 1)])


@pytest.mark.parametrize("queue", QUEUES)
def test_a_stop_before_the_ack_sends_no_row_a_second_time(tmp_path, queue):
    """Red before the ids were kept: the next process sent them all again."""
    w = world(tmp_path, queue)
    n = len(w.rows)
    w.trouble = ["stop"]
    assert w.tick(w.process()) is True
    assert w.out() == n and w.acked == [] and len(w.kept()) == n
    second = w.process()
    assert w.tick(second) is False
    assert w.out() == n and sorted(w.acked) == sorted(queue.key(r) for r in w.rows)
    assert w.kept() == [], "a mark goes out with its ack"


@pytest.mark.parametrize("queue", QUEUES)
def test_an_ack_that_was_not_taken_keeps_the_ids_over_a_restart(tmp_path, queue):
    w = world(tmp_path, queue)
    n = len(w.rows)
    w.trouble = [503, 503]
    w.tick(w.process())
    assert w.out() == n and w.acked == [] and len(w.kept()) == n
    second = w.process()
    w.tick(second)                          # the second 503
    assert w.out() == n and w.acked == [] and len(w.kept()) == n
    w.tick(second)
    assert w.out() == n and len(w.acked) == n and w.kept() == []


@pytest.mark.parametrize("queue", PAGES)
def test_a_stop_in_the_middle_of_a_page_leaves_only_the_rest_to_send(tmp_path, queue):
    """The mark is written after each row, not once for the page."""
    w = world(tmp_path, queue)
    first = w.process()
    first.memory.kill_after = (queue.key(w.rows[1]), queue.sent)
    assert w.tick(first) is True
    assert w.out() == 2 and len(w.kept()) == 2
    w.tick(w.process())
    assert w.out() == 3 and len(w.acked) == 3 and w.kept() == []


@pytest.mark.parametrize("queue", QUEUES)
def test_a_new_row_goes_out_beside_one_that_is_only_acked(tmp_path, queue):
    w = world(tmp_path, queue, n=1)
    w.trouble = ["stop"]
    w.tick(w.process())
    w.rows.append(queue.row(2))
    w.tick(w.process())
    assert w.out() == 2 and len(w.acked) == 2 and w.kept() == []


@pytest.mark.parametrize("cut", ["the answer is lost", "a stop before the mark"])
@pytest.mark.parametrize("queue", QUEUES)
def test_a_row_sent_again_without_its_mark_stands_once(tmp_path, queue, cut):
    """Discord has the message and the bot does not know it. It sends the row
    again with the nonce of the first try. Red before the rows carried one:
    the first row stood twice."""
    w = world(tmp_path, queue, n=2)
    once = B.Once(w.channel, bot=w.bot)
    first = w.process()
    if cut == "the answer is lost":
        once.lose = 1
        assert w.tick(first) is False
    else:
        first.memory.kill_before = str(queue.key(w.rows[0]))
        assert w.tick(first) is True
    assert w.kept() == []
    second = w.process()
    for _ in range(2):
        w.tick(second)
    assert w.out() == 2 and len(w.acked) == 2 and w.kept() == []
    assert len(once.nonces) == 3 and len(set(once.nonces)) == 2


@pytest.mark.parametrize("queue, field", [(Posts, "revision"), (Streams, "revision"),
                                          (Flags, "discord_evidence_revision")])
def test_a_text_that_changed_meanwhile_is_a_message_of_its_own(tmp_path, queue, field):
    """With the nonce of the older text Discord would answer with that one, and
    the bot would ack a text nobody has seen."""
    w = world(tmp_path, queue)
    once = B.Once(w.channel, lose=1)
    w.tick(w.process())
    w.rows[0][field] = 2
    w.tick(w.process())
    assert w.out() == 2 and len(set(once.nonces)) == 2


def test_a_stream_post_moved_to_the_end_is_a_new_message(tmp_path):
    """The same text at the same revision: only the message it takes the place
    of is another one."""
    w = world(tmp_path, Streams)
    B.Once(w.channel)
    w.tick(w.process())
    w.acked.clear()
    w.channel.last_message_id = 1
    w.tick(w.process())
    assert w.out() == 2 and [str(m.id) for m in w.channel.messages] == [w.rows[0]["message_id"]]


def test_a_ping_nothing_was_posted_for_is_not_kept(tmp_path):
    """No account to name: acked as not deliverable, at every tick until the
    ack lands. Kept, it would be acked as posted, and a player who links
    meanwhile would not be posted for."""
    w = World(tmp_path, Pings, [Pings.row(1, discord_id=None)])
    w.trouble = [503]
    w.tick(w.process())
    assert w.out() == 0 and w.kept() == []
    w.rows[0]["discord_id"] = "101"
    w.tick(w.process())
    assert w.out() == 1 and w.acked == ["p1"]


def test_a_notice_kind_this_bot_does_not_know_is_left_to_a_newer_one(tmp_path):
    """An older bot acks a kind it does not know unsent. When that ack did not
    land, the notice is still open, and a newer bot sends it."""
    w = World(tmp_path, Notices, [Notices.row(1, notice_type="a_new_kind")])
    w.trouble = [503]
    w.tick(w.process())
    assert w.out() == 0 and w.kept() == []
    newer = w.process()
    newer.ns["_TMATCH_NOTICE_KINDS"] = {"a_new_kind"}
    w.tick(newer)
    assert w.bot.dms_to(101) == ["a_new_kind m1"] and w.acked == ["n1"]


def test_a_notice_discord_refuses_is_not_tried_again_after_a_restart(tmp_path):
    """Closed messages are Discord's answer to the notice, so it is kept like a
    sent one, until its ack lands."""
    w = world(tmp_path, Notices, n=1)
    w.bot.dm_fail[101] = [B.Forbidden("closed")]        # the first try alone: a second one would stand
    w.trouble = [503]
    w.tick(w.process())
    assert w.out() == 0 and len(w.kept()) == 1
    w.tick(w.process())
    assert w.out() == 0 and w.acked == ["n1"] and w.kept() == []


def test_a_refused_message_is_acked_as_refused_after_a_restart(tmp_path):
    """The outcome is kept with the id: a direct message Discord refused is
    not acked as delivered by the next process, and not tried again."""
    w = world(tmp_path, Messages, n=1)
    w.bot.dm_fail[101] = [B.Forbidden("closed")]
    w.trouble = [503]
    w.tick(w.process())
    assert w.out() == 0 and [value for _key, value in w.kept()] == [True]
    second = w.process()
    w.tick(second)
    acks = [c.payload for c in second.calls if c.method == "POST"]
    assert w.out() == 0 and [(a["dm_ids"], a["undeliverable"]) for a in acks] == [(["d1"], True)]
    assert w.kept() == []


def test_a_post_corrected_between_its_send_and_its_ack_is_still_corrected(tmp_path):
    """The next process acks the revision that went out, not the one the row has
    by then. Red when it named the row's: the api then took the new text for
    shown, and the old one stood in the channel for good."""
    w = world(tmp_path, Posts)
    w.trouble = ["stop"]
    w.tick(w.process())
    w.rows[0].update(content="text 1, corrected", revision=2)
    second = w.process()
    w.tick(second)
    assert [c.params.get("revision") for c in second.calls if c.method == "POST"][0] == 1
    w.tick(second)
    assert w.out() == 1 and [m.content for m in w.channel.messages] == ["text 1, corrected"]
    assert w.acked == [1] and w.kept() == []


def test_a_stream_post_is_edited_after_its_id_went_to_the_server(tmp_path):
    """The id is dropped with every ack that landed: the server hands it back."""
    w = world(tmp_path, Streams)
    w.tick(w.process())
    assert w.out() == 1 and w.kept() == []
    w.acked.clear()                         # a living post stays in the feed
    w.rows[0]["revision"] = 2
    w.tick(w.process())
    assert w.out() == 1 and [m.edits for m in w.channel.messages] == [1]


def test_a_stream_post_moved_to_the_end_is_found_after_a_stop(tmp_path):
    """Somebody wrote below the living post: it is deleted and posted again. A
    stop before that ack leaves the server with the deleted message's id. Red
    before the ids were kept: a second living post beside the first."""
    w = world(tmp_path, Streams)
    w.tick(w.process())
    w.acked.clear()
    w.channel.last_message_id = 1
    w.trouble = ["stop"]
    assert w.tick(w.process()) is True
    assert w.out() == 2 and len(w.channel.messages) == 1
    w.rows[0]["revision"] = 2
    w.tick(w.process())
    assert w.out() == 2 and len(w.channel.messages) == 1 and w.kept() == []
    assert w.rows[0]["message_id"] == str(w.channel.messages[0].id)


def test_a_flag_whose_evidence_changed_meanwhile_is_posted_again(tmp_path):
    """The revision is kept with the id, so the next process does not ack an
    evidence the admins never saw."""
    w = world(tmp_path, Flags)
    w.trouble = ["stop"]
    w.tick(w.process())
    w.rows[0]["discord_evidence_revision"] = 2
    w.tick(w.process())
    assert w.out() == 2 and w.acked == ["f1"] and w.kept() == []
