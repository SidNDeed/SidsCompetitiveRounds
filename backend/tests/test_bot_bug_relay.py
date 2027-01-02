"""Bug reports and their events: every post is made, once, over failed sends,
failed acks and a restart of the bot.

The fake api keeps what it has not been told is done, as the two feeds do."""

import sys
from types import SimpleNamespace

import pytest

import bot_restart_rig as B
import discord_collection_harness as H

if str(H.BACKEND) not in sys.path:
    sys.path.append(str(H.BACKEND))

import bot_memory  # noqa: E402


class NotFound(H._HTTPException):
    pass


class Forbidden(H._HTTPException):
    pass


class Embed(SimpleNamespace):
    def __init__(self, title=None, description=None, color=None):
        super().__init__(title=title, fields=[])

    def add_field(self, **kw):
        self.fields.append(kw)

    def set_footer(self, **kw):
        pass


class World:
    """The api, Discord, and a process of the bot over `folder` that restart()
    replaces. `trouble` names per kind of call the exceptions to raise, first
    to last; "ack" names the statuses the acks answer. `once` lays Discord's
    rule for nonces over all sends."""

    def __init__(self, folder, *, reports=(), events=(), once=None):
        self.folder, self.once = folder, once
        self.reports, self.events = list(reports), list(events)
        self.posts, self.lines, self.dms, self.threads = [], [], [], []
        self.threads_of = []            # the message each new thread was made from
        self.trouble = {"post": [], "thread": [], "line": [], "dm": [], "lookup": [], "ack": []}
        self.restart()

    def _maybe(self, kind):
        if self.trouble[kind]:
            step = self.trouble[kind].pop(0)
            if step is not None:
                raise step

    async def __call__(self, call):
        if call.path == "/bug-reports/recent?unposted=true":
            return H.Reply(200, json={"reports": self.reports})
        if call.path == "/bug-reports/events/recent?unnotified=true":
            return H.Reply(200, json={"events": self.events})
        status = self.trouble["ack"].pop(0) if self.trouble["ack"] else 200
        if status != 200:
            return H.Reply(status, json={"detail": "starting"})
        if call.path.endswith("/events/ack"):
            self.events = [e for e in self.events if e["event_id"] not in call.payload["event_ids"]]
        else:
            self.reports = [r for r in self.reports if f"/{r['id']}/" not in call.path]
        return H.Reply(200, json={"acked": 1})

    def restart(self):
        world = self

        class Thread(SimpleNamespace):
            async def send(self, text, *, nonce):
                world._maybe("line")
                world.lines.append(text)

        class Channel:
            @property
            def threads(self):
                world._maybe("lookup")
                found = [Thread(name=n, archived=False) for n in world.threads]
                for thread in found if world.once else ():
                    thread.send = world.once.over(thread.send)
                return found

            async def archived_threads(self, limit):
                for n in ():
                    yield n

            async def send(self, content=None, *, embed=None, nonce):
                world._maybe("post")
                world.posts.append(content if embed is None else embed.title)
                return self.get_partial_message(9000 + len(world.posts))

            def get_partial_message(self, mid):
                async def create_thread(name, auto_archive_duration):
                    world._maybe("thread")
                    world.threads.append(name)
                    world.threads_of.append(mid)
                return SimpleNamespace(id=mid, create_thread=create_thread)

        async def dm(embed, nonce):
            world._maybe("dm")
            world.dms.append(embed.title)
        channel, user = Channel(), SimpleNamespace(send=dm)
        if self.once:
            for place in (channel, user):
                place.send = self.once.over(place.send)
        self.rig = H.BotRig(
            self, funcs={"api_get", "api_post", "poll_bug_reports", "_ack_bug_report", "poll_bug_report_events",
                         "_ack_bug_events", "_post_bug_event_to_thread", "_bug_thread_for"},
            assigns={"_RESULT_REFUSED"},
            extra={"BUG_REPORTS_CHANNEL_ID": 9,
                   "_memory": bot_memory.BotMemory(self.folder, log=lambda line: None, ismount=lambda p: True),
                   "bot": SimpleNamespace(get_channel=lambda cid: channel, get_user=lambda uid: user),
                   "discord": SimpleNamespace(
                       Embed=Embed, NotFound=NotFound, Forbidden=Forbidden,
                       utils=SimpleNamespace(escape_markdown=lambda s, **k: str(s)))})

    def ticks(self, n=1):
        for _ in range(n):
            H.run(self.rig.ns["poll_bug_reports"]())
            H.run(self.rig.ns["poll_bug_report_events"]())
        return self


def report(n):
    return {"id": f"r{n}", "bug_number": n, "display_name": "Ann", "description": "it broke"}


def event(eid="e1", etype="comment", **kw):
    return {"event_id": eid, "event_type": etype, "bug_report_id": "r4", "bug_number": 4,
            "reporter_discord_id": "55",
            "reporter_steam_id": "a", "actor_steam_id": "b", "actor_name": "Bob", "comment": "look here",
            "old_status": "open", "new_status": "triaged", "description_snippet": "it broke", **kw}


# -- reports --------------------------------------------------------------------

def test_a_report_whose_post_failed_is_posted_at_the_next_tick(tmp_path):
    """Red on the old code: it was marked before the send and stayed out until
    the bot was started again."""
    w = World(tmp_path, reports=[report(1), report(2)])
    w.trouble["post"] = [RuntimeError("500")]
    w.ticks(1)
    assert len(w.posts) == 1 and [r["id"] for r in w.reports] == ["r1"]
    w.ticks(1)
    assert len(w.posts) == 2 and w.reports == []


@pytest.mark.parametrize("restart", [False, True])
def test_a_message_whose_answer_was_lost_stands_once(tmp_path, restart):
    """The report's post, the line in its thread and the reporter's message.
    Red before they carried a nonce: each of them stood twice."""
    once = B.Once(lose=1)
    w = World(tmp_path, reports=[report(4)], once=once).ticks(1)
    if restart:
        w.restart()
    assert len(w.ticks(1).posts) == 1 and w.threads_of == [9001] and w.reports == []
    w.events, once.lose = [event()], 2
    w.ticks(1)
    if restart:
        w.restart()
    w.ticks(1)
    assert len(w.lines) == 1 and len(w.dms) == 1 and w.events == []
    assert len(once.nonces) == 6 and len(set(once.nonces)) == 3


@pytest.mark.parametrize("restart", [False, True])
def test_a_report_whose_ack_failed_is_acked_again_and_not_posted_again(tmp_path, restart):
    """Red on the old code: without a restart the ack was never sent again, and
    a restart posted a second report with a second thread."""
    w = World(tmp_path, reports=[report(1)])
    w.trouble["ack"] = [503]
    w.ticks(1)
    assert len(w.posts) == 1 and len(w.reports) == 1
    if restart:
        w.restart()
    w.ticks(2)
    assert len(w.posts) == 1 and len(w.threads) == 1 and w.reports == []


def test_a_report_whose_embed_is_refused_is_posted_once_as_a_bare_line(tmp_path):
    """A 400 is final: without the bare line the embed is sent at every tick."""
    w = World(tmp_path, reports=[report(7)])
    w.trouble["post"], w.trouble["ack"] = [H._HTTPException(400)], [503]
    w.ticks(1)
    w.restart()
    w.ticks(2)
    assert w.posts == ["bug report #7: its text cannot be shown here, open it in the game"]
    assert len(w.threads) == 1 and w.reports == []


@pytest.mark.parametrize("restart", [False, True])
def test_a_thread_that_was_not_made_is_made_again_from_the_same_post(tmp_path, restart):
    """Red on the old code: the report was acked and had no thread for good."""
    w = World(tmp_path, reports=[report(1)])
    w.trouble["thread"] = [H._HTTPException(503), RuntimeError("no answer")]
    w.ticks(1)
    assert len(w.posts) == 1 and w.threads == [] and len(w.reports) == 1
    if restart:
        w.restart()
    w.ticks(1)
    assert w.threads == [] and len(w.reports) == 1
    w.ticks(2)
    assert w.posts == ["#1 \u2014 [MEDIUM / OTHER]"] and w.threads_of == [9001] and w.reports == []


@pytest.mark.parametrize("status", [400, 403, 404])
def test_a_thread_discord_refuses_is_not_asked_for_again(tmp_path, status):
    """Not allowed, the post is gone, or it has a thread already."""
    w = World(tmp_path, reports=[report(1)])
    w.trouble["thread"], w.trouble["ack"] = [H._HTTPException(status)], [503]
    w.ticks(1)
    w.restart()
    w.ticks(2)
    assert len(w.posts) == 1 and w.threads == [] and w.reports == []


# -- events ---------------------------------------------------------------------

def test_a_comment_waits_for_the_thread_that_is_still_to_be_made(tmp_path):
    """Red on the old code: with no thread to write in, the line counted as
    done."""
    w = World(tmp_path, reports=[report(4)], events=[event()])
    w.trouble["thread"] = [RuntimeError("no answer")]
    w.ticks(1)
    assert w.lines == [] and len(w.dms) == 1 and len(w.events) == 1
    w.ticks(1)
    assert len(w.lines) == 1 and len(w.dms) == 1 and w.events == [] and w.reports == []


def with_thread(folder, *events):
    w = World(folder, events=events)
    w.threads = ["#4 Ann - other"]
    return w


@pytest.mark.parametrize("etype", ["comment", "status_change"])
def test_an_event_reaches_the_thread_and_the_reporter_once(tmp_path, etype):
    w = with_thread(tmp_path, event(etype=etype)).ticks(3)
    assert len(w.lines) == 1 and len(w.dms) == 1 and w.events == []


@pytest.mark.parametrize("restart", [False, True])
def test_a_dm_that_failed_is_sent_again_without_a_second_thread_line(tmp_path, restart):
    """Red on the old code: each try wrote the line in the thread again."""
    w = with_thread(tmp_path, event())
    w.trouble["dm"] = [RuntimeError("500"), RuntimeError("500")]
    w.ticks(2)
    if restart:
        w.restart()
    w.ticks(1)
    assert len(w.lines) == 1 and len(w.dms) == 1 and w.events == []


@pytest.mark.parametrize("kind", ["line", "lookup"])
@pytest.mark.parametrize("who", ["a reporter with a DM", "a reporter without"])
def test_a_thread_line_that_failed_is_posted_again_without_a_second_dm(tmp_path, kind, who):
    """Red on the old code: the error was swallowed and the event acked."""
    linked = who == "a reporter with a DM"
    w = with_thread(tmp_path, event(**({} if linked else {"reporter_discord_id": None})))
    w.trouble[kind] = [RuntimeError("500")]
    w.ticks(1)
    assert w.lines == [] and len(w.events) == 1
    w.ticks(1)
    assert len(w.lines) == 1 and len(w.dms) == (1 if linked else 0) and w.events == []


@pytest.mark.parametrize("restart", [False, True])
def test_an_event_whose_ack_failed_is_acked_again_only(tmp_path, restart):
    w = with_thread(tmp_path, event())
    w.trouble["ack"] = [503]
    w.ticks(1)
    if restart:
        w.restart()
    w.ticks(1)
    assert len(w.lines) == 1 and len(w.dms) == 1 and w.events == []


def test_what_discord_refuses_for_good_does_not_keep_the_event(tmp_path):
    w = with_thread(tmp_path, event())
    w.trouble["line"], w.trouble["dm"] = [Forbidden(403)], [Forbidden(403)]
    w.ticks(1)
    assert w.lines == [] and w.dms == [] and w.events == []


def test_a_thread_line_refused_as_text_is_not_sent_again(tmp_path):
    w = with_thread(tmp_path, event())
    w.trouble["line"], w.trouble["ack"] = [H._HTTPException(400)], [503]
    w.ticks(1)
    w.restart()
    w.ticks(2)
    assert w.lines == [] and len(w.dms) == 1 and w.events == []


def test_a_dm_refused_as_text_is_not_sent_again(tmp_path):
    w = with_thread(tmp_path, event())
    w.trouble["dm"], w.trouble["ack"] = [H._HTTPException(400)], [503]
    w.ticks(1)
    w.restart()
    w.ticks(2)
    assert len(w.lines) == 1 and w.dms == [] and w.events == []


def test_a_report_without_a_thread_still_gets_its_dm(tmp_path):
    w = World(tmp_path, events=[event()]).ticks(2)
    assert w.lines == [] and len(w.dms) == 1 and w.events == []
