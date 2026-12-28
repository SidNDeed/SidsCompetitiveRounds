"""The chat relay over a rebuild of the bot, and over an api that is away.

Game to Discord: the place in the feed is on the folder that outlives the
container; lines written while the bot was away are posted when they are not
older than 5 minutes, older ones are counted in one log line. Discord to game:
a line the api did not take gets one reaction, and no second try."""

import ast
import asyncio
import collections
import json
import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

import bot_restart_rig as B
import discord_collection_harness as H

FUNCS = {"_chat_cursor_load", "_chat_cursor_save", "_chat_posted_load", "_note_chat_posted", "_entry_db_id",
         "_entry_msg_id", "_fetch_chat_since", "_chat_line_age_s", "_catchup_ingame_since", "_claim_msg_id",
         "_unclaim_msg_id", "_mark_delivered", "_forward_ingame_to_discord"}
ASSIGNS = {"_CHAT_CATCHUP_MAX_AGE_S", "_CHAT_SEND_FAIL_CAP", "_chat_send_failures", "_catchup_primed",
           "_catchup_started", "_CHAT_SINCE_PAGE_LIMIT", "_RECENT_IDS_CAP", "_recent_ids_q", "_recent_ids_set",
           "_DELIVERED_IDS_CAP", "_delivered_ids_q", "_delivered_ids_set", "_last_relayed_ts"}


def _start_lines():
    """The module's own two lines that read the file at a start: the place,
    then the ids above it."""
    names = {"_chat_relay_cursor", "_chat_posted_above"}
    body = [node for node in ast.parse(H.bot_source()).body if isinstance(node, ast.Assign)
            and names & {t.id for t in ast.walk(node.targets[0]) if isinstance(t, ast.Name)}]
    assert len(body) == 2
    return compile(ast.Module(body=body, type_ignores=[]), "discord_bot.py", "exec")


START = _start_lines()


class World:
    """The feed, the channel, and a process of the bot whose files are in
    `folder`. `posted` is every line Discord took, `fails` how many of the
    next ones it does not take, `stop_at` the line the process ends before."""

    def __init__(self, folder):
        self.path, self.rows, self.posted = str(folder / "cursor.json"), [], []
        self.fails, self.stop_at = 0, None
        self.restart()

    def write(self, *ages, source="ingame"):
        for age in ages:
            when = datetime.now(timezone.utc) - timedelta(seconds=age)
            n = len(self.rows) + 1
            self.rows.append({"id": n, "source": source, "message": f"line {n}", "timestamp": when.isoformat()})
        return self

    async def send(self, content, **kw):
        n = int(content.rsplit(" ", 1)[1])
        if n == self.stop_at:
            self.stop_at = None
            raise B.Killed(f"before line {n}")
        if self.fails:
            self.fails -= 1
            raise RuntimeError("not taken")
        self.posted.append(n)
        return SimpleNamespace(id=9000 + len(self.posted))

    async def __call__(self, call):
        assert call.path == "/internal/chat/since"
        after, limit = int(call.params["after_id"]), int(call.params["limit"])
        return H.Reply(200, json={"max_id": len(self.rows),
                                  "messages": [r for r in self.rows if r["id"] > after][:limit]})

    def restart(self):
        async def mirror(*a, **kw):
            return None
        channel = SimpleNamespace(id=5, send=self.send)
        self.rig = H.BotRig(self, funcs=FUNCS, assigns=ASSIGNS, extra={
            "os": os, "collections": collections, "_CHAT_CURSOR_FILE": self.path, "CHAT_CHANNEL_ID": 5,
            "CHAT_CHAN_BY_LANG": {"global": 5}, "_chat_route_warned": set(), "_register_chat_mirror": mirror,
            "_memory": B.Memory("no folder", mounted=False),
            "bot": SimpleNamespace(get_channel=lambda cid: channel)})
        ns = self.rig.ns
        exec(START, ns)
        ns["_chat_catchup_lock"] = asyncio.Lock()
        return self

    def live(self, *ids):
        """The lines the websocket brought, in the order it brought them."""
        for n in ids:
            H.run(self.rig.ns["_forward_ingame_to_discord"](self.rows[n - 1]))
        return self

    def file(self):
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)

    def ticks(self, n=1):
        async def go():
            for _ in range(n):
                await self.rig.ns["_catchup_ingame_since"]()
        H.run(go())
        return self

    def counted(self):
        return [line for line in self.rig.logs if "passed over" in str(line)]


def test_the_place_is_on_the_folder_that_outlives_the_container():
    """Red on the old code: /tmp, which every deploy empties."""
    ns = {}
    exec(compile(H.lift(set(), {"_CHAT_CURSOR_FILE"}), "bot", "exec"), ns)
    assert ns["_CHAT_CURSOR_FILE"].startswith("/opt/bot-state/")


def test_a_line_written_while_the_bot_was_away_is_posted_once(tmp_path):
    w = World(tmp_path).write(10_000).ticks(1)
    assert w.posted == []                              # the first start posts nothing old
    w.write(120)
    assert w.restart().ticks(2).posted == [2]
    assert w.restart().ticks(2).posted == [2] and w.counted() == []


def test_lines_older_than_the_limit_are_counted_in_one_log_line(tmp_path):
    """Red on the old code: with a kept place every old line was posted."""
    w = World(tmp_path).ticks(1)
    w.write(1200, 900, 400, 100)
    w.write(500, source="discord")
    w.restart().ticks(2)
    assert w.posted == [4]
    assert len(w.counted()) == 1 and "3 line(s)" in str(w.counted()[0])


def test_the_limit_is_for_the_start_only(tmp_path):
    """A line that Discord would not take for longer than the limit is still
    posted by the process that saw it come."""
    w = World(tmp_path).ticks(2)
    w.write(1200)
    assert w.ticks(1).posted == [1]


def test_a_start_whose_first_pass_halts_keeps_the_limit(tmp_path):
    w = World(tmp_path).ticks(1)
    w.write(100, 900)
    w.fails = 1
    w.restart().ticks(1)
    assert w.posted == []
    assert w.ticks(2).posted == [1] and len(w.counted()) == 1


def test_a_stop_while_the_place_is_written_leaves_the_one_before(tmp_path):
    """Red on the old code: the file was emptied first, so the next start found
    no place, took the end of the feed for it and never posted line 3."""
    w = World(tmp_path).write(10_000).ticks(1)

    def half(what, f):
        f.write(json.dumps(what)[:6])
        raise B.Killed("in the middle of the file")
    w.rig.ns["json"] = SimpleNamespace(load=json.load, dump=half)
    w.write(60)
    with pytest.raises(B.Killed):
        w.ticks(1)
    w.write(30)
    assert 3 in w.restart().ticks(1).posted
    assert w.file()["max_id"] == 3


# -- what is in Discord above the kept place ------------------------------------

def test_a_line_posted_live_is_not_posted_again_after_a_restart(tmp_path):
    """The live path does not move the place: the catch-up does, every 30 s.
    Red before the ids were kept beside it: 1 and 2 were posted twice."""
    w = World(tmp_path).ticks(1)
    w.write(20, 10).live(1, 2)
    assert w.posted == [1, 2] and w.file() == {"max_id": 0, "posted": [1, 2]}
    w.write(5)                                         # while the bot is away
    assert w.restart().ticks(2).posted == [1, 2, 3]
    assert w.file() == {"max_id": 3, "posted": []}, "an id goes when the place passes it"


def test_a_line_the_websocket_did_not_bring_is_posted_after_a_restart(tmp_path):
    """Why the live path keeps ids, and does not move the place itself."""
    w = World(tmp_path).ticks(1)
    w.write(20, 10).live(2)
    assert w.restart().ticks(2).posted == [2, 1]


def test_a_stop_inside_a_page_posts_only_the_rest_of_it(tmp_path):
    """The place is written once a page. Red before: 1 and 2 were posted twice."""
    w = World(tmp_path).ticks(1)
    w.write(40, 30, 20)
    w.stop_at = 3
    with pytest.raises(B.Killed):
        w.ticks(1)
    assert w.posted == [1, 2]
    assert w.restart().ticks(2).posted == [1, 2, 3]


@pytest.mark.parametrize("restart", [False, True])
def test_a_line_whose_answer_was_lost_stands_once(tmp_path, restart):
    """Red before the line carried its nonce: line 1 stood twice."""
    w = World(tmp_path).ticks(1)
    once = B.Once(w, lose=1)
    w.restart().write(20, 10).ticks(1)
    if restart:
        w.restart()
    assert w.ticks(2).posted == [1, 2]
    assert len(once.nonces) == 3 and len(set(once.nonces)) == 2


def test_a_live_line_before_the_first_place_writes_no_file(tmp_path):
    """A file without a place would hold 0: the next start would go through
    the whole table for lines it missed."""
    w = World(tmp_path).write(10_000, 5).live(2)
    assert not os.path.exists(w.path)
    assert w.ticks(1).file() == {"max_id": 2, "posted": []}
    assert w.restart().ticks(1).posted == [2]


@pytest.mark.parametrize("beside", [{}, {"posted": 7}, {"posted": ["?"]}])
def test_a_list_that_cannot_be_read_does_not_cost_the_place(tmp_path, beside):
    """Without the list, as the version before this one wrote the file, too."""
    w = World(tmp_path).write(10_000, 5)
    with open(w.path, "w", encoding="utf-8") as f:
        json.dump({"max_id": 1, **beside}, f)
    assert w.restart().ticks(1).posted == [2]


def test_a_long_gap_is_drained_over_its_pages(tmp_path):
    w = World(tmp_path).ticks(1)
    w.write(*[900] * 130, *[60] * 20)
    assert w.restart().ticks(1).posted == list(range(131, 151))
    assert sum("passed over" in str(line) for line in w.rig.logs) == 1


# -- Discord to the game --------------------------------------------------------

def line(rig_answer):
    """One chat line written in a mapped channel; (reactions, requests)."""
    marks, dispatched = [], []

    async def add_reaction(emoji):
        marks.append(emoji)

    async def process(message):
        dispatched.append(message)

    async def nothing(*a, **k):
        return None

    async def api(call):
        assert call.path == "/chat/post"
        if isinstance(rig_answer, Exception):
            raise rig_answer
        return rig_answer

    class DMChannel:
        pass
    rig = H.BotRig(api, funcs={"on_message", "_mark_not_relayed"}, assigns=(), extra={
        "RELEASES_CHANNEL_ID": 0, "CHAT_LANG_BY_CHAN": {5: "global"}, "_is_registered_command": lambda s: False,
        "_discord_chat_plain_content": lambda m: m.content, "bot": SimpleNamespace(process_commands=process),
        "_room_code_warning_task": nothing, "_faq_discord_task": nothing,
        "discord": SimpleNamespace(Message=object, DMChannel=DMChannel, Forbidden=H._HTTPException)})
    message = SimpleNamespace(
        id=1, content="gg", channel=SimpleNamespace(id=5), add_reaction=add_reaction,
        author=SimpleNamespace(id=2, bot=False, name="ann", global_name=None))

    async def go():
        await rig.ns["on_message"](message)
        await asyncio.sleep(0)
    H.run(go())
    assert len(dispatched) == 1
    return marks, len(rig.calls)


@pytest.mark.parametrize("answer", [H.Reply(500, json={}), H.Reply(503, json={}),
                                    H.Reply(200, json={"status": "posted"}, delay=6.0), RuntimeError("refused")])
def test_a_line_the_api_did_not_take_gets_one_reaction_and_no_second_try(answer):
    """Red on the old code: its author saw nothing."""
    assert line(answer) == (["\u26a0\ufe0f"], 1)


@pytest.mark.parametrize("status", ["posted", "empty", "censored", "muted"])
def test_a_line_the_api_answered_gets_no_mark(status):
    """Also a line the api refused by a rule: a mark there would show a mute to
    the whole channel."""
    assert line(H.Reply(200, json={"status": status})) == ([], 1)
