"""The loops start without waiting for Discord's slash commands, and what lives
as long as the process is started once (discord_bot.on_ready, _sync_commands)."""
import ast
import asyncio
import copy
import os
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

BOT = Path(os.environ.get("SCR_BOT_SRC") or Path(__file__).resolve().parents[1] / "discord_bot.py")
TREE = ast.parse(BOT.read_text(encoding="utf-8"))


def top(name):
    found = [n for n in TREE.body if isinstance(n, ast.AsyncFunctionDef) and n.name == name]
    assert len(found) == 1, f"{name}: {len(found)} definitions"
    node = copy.deepcopy(found[0])
    node.decorator_list = []
    return node


def load(ns, name):
    exec(compile(ast.Module(body=[top(name)], type_ignores=[]), str(BOT), "exec"), ns)
    return ns[name]


def make_ready():
    """on_ready over fake loops; Discord never answers the slash commands."""
    fn = top("on_ready")
    loops = {n.func.value.id for n in ast.walk(fn) if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Attribute) and n.func.attr == "is_running"}
    task_names = {n.args[0].func.id for n in ast.walk(fn) if isinstance(n, ast.Call)
                  and isinstance(n.func, ast.Attribute) and n.func.attr == "create_task"}
    started, tasks, sessions, lines = [], [], [], []

    async def never():
        await asyncio.Event().wait()

    class Loop:
        def __init__(self, name):
            self.name, self.on = name, False

        def is_running(self):
            return self.on

        def start(self):
            self.on = True
            started.append(self.name)

    def session(**_k):
        sessions.append(1)
        return SimpleNamespace()
    ns = {"asyncio": SimpleNamespace(create_task=tasks.append), "aiohttp": SimpleNamespace(ClientSession=session),
          "bot": SimpleNamespace(tree=SimpleNamespace(sync=never), user="t", guilds=[]),
          "datetime": datetime, "timezone": timezone, "http_session": None, "API_SECRET_KEY": "k",
          "_bridge_readers_started": False, "CHAT_CHANNEL_ID": 1, "ADMIN_CHANNEL_ID": 2, "_BOT_GEN": "t",
          "_pc_card_art_signal": lambda: "a", "_pc_fix_ready_line": lambda: "b", "_pc_card_gif_signal": lambda: "c",
          "print": lambda *a, **k: lines.append(" ".join(map(str, a)))}
    ns.update({name: Loop(name) for name in loops})
    ns.update({name: (lambda n=name: n) for name in task_names})
    return load(ns, "on_ready"), loops, started, tasks, sessions, lines


def test_every_loop_starts_while_discord_keeps_the_commands_waiting():
    ready, loops, started, tasks, _sessions, lines = make_ready()
    asyncio.run(asyncio.wait_for(ready(), 5))
    assert len(loops) > 25 and sorted(started) == sorted(loops)
    assert "_sync_commands" in tasks
    assert lines[-1].startswith("[BOT-READY]")


def test_a_new_discord_session_starts_nothing_twice():
    ready, loops, started, tasks, sessions, _lines = make_ready()

    async def twice():
        await ready()
        await ready()
    asyncio.run(asyncio.wait_for(twice(), 5))
    assert len(started) == len(loops) and sessions == [1]
    for name in ("chat_ws_listener", "twitch_chat_bridge", "youtube_chat_bridge", "twitch_chat_outbound",
                 "_sync_commands"):
        assert tasks.count(name) == 1, name
    # A release post written while the bot was away is fetched on each session.
    assert tasks.count("backfill_release_posts") == 2


def commands(answers):
    sleeps, lines = [], []

    async def sync():
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a

    async def sleep(s):
        sleeps.append(s)
    ns = {"bot": SimpleNamespace(tree=SimpleNamespace(sync=sync)), "asyncio": SimpleNamespace(sleep=sleep),
          "print": lambda *a, **k: lines.append(" ".join(map(str, a)))}
    asyncio.run(load(ns, "_sync_commands")())
    return sleeps, lines


def test_a_failed_registration_is_tried_again():
    sleeps, lines = commands([RuntimeError("x"), ["one", "two"]])
    assert sleeps == [30] and lines[-1] == "[BOT-COMMANDS] 2 slash commands registered"


def test_the_third_failure_is_the_last_try():
    left = [RuntimeError("x")] * 4
    sleeps, lines = commands(left)
    assert sleeps == [30, 300] and len(left) == 1
    assert len(lines) == 3 and all("RuntimeError" in ln for ln in lines)
