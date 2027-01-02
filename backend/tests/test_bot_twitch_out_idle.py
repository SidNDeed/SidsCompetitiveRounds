"""The Twitch copy of the chat rests while nobody writes: no read every two
seconds and no file written for a place that did not move
(discord_bot.twitch_chat_outbound, chat_ws_listener, lifted from the file)."""
import ast
import asyncio
import copy
import os
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

BOT = Path(os.environ.get("SCR_BOT_SRC") or Path(__file__).resolve().parents[1] / "discord_bot.py")
TREE = ast.parse(BOT.read_text(encoding="utf-8"))


def load(ns, name):
    found = [n for n in TREE.body if isinstance(n, ast.AsyncFunctionDef) and n.name == name]
    assert len(found) == 1, f"{name}: {len(found)} definitions"
    node = copy.deepcopy(found[0])
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(BOT), "exec"), ns)
    return ns[name]


class Answer:
    status = 200

    def __init__(self, body):
        self.body = body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_a):
        return False

    async def json(self):
        return self.body


def outbound(pages):
    """twitch_chat_outbound at place 10. `pages`: the messages of each read, then none."""
    seen = SimpleNamespace(reads=[], saves=[], sent=[], wake=asyncio.Event())

    def get(_url, params=None, **_k):
        seen.reads.append(params["after_id"])
        return Answer({"messages": pages.pop(0) if pages else [], "locked": 0})

    async def yes():
        return True

    async def unlocked():
        return 0

    async def send(text):
        seen.sent.append(text)
        return "sent", ""
    ns = {"asyncio": asyncio, "datetime": datetime, "timezone": timezone, "API_BASE_URL": "http://t",
          "API_SECRET_KEY": "k", "aiohttp": SimpleNamespace(ClientTimeout=lambda **k: None),
          "http_session": SimpleNamespace(get=get), "_twitch_creds_present": lambda: True, "_twitch_resolve_ids": yes,
          "_twitch_out_cursor_load": lambda: 10, "_twitch_out_cursor_save": seen.saves.append,
          "_outbound_locked": unlocked, "_twitch_send_chat": send, "_twitch_out_format": lambda e: e["message"],
          "_register_chat_mirror": None, "_twitch_ids": {"broadcaster_id": "1"}, "_twitch_out_skipped_old": 0,
          "_TWITCH_OUT_MAX_AGE_S": 300, "_TWITCH_OUT_PACE_S": 0, "_TWITCH_OUT_IDLE_S": 30,
          "_twitch_out_wake": seen.wake, "print": lambda *a, **k: None}
    return load(ns, "twitch_chat_outbound"), seen, ns


async def let_run(coro_fn, steps):
    task = asyncio.create_task(coro_fn())
    try:
        await asyncio.sleep(0.1)
        for step in steps:
            step()
            await asyncio.sleep(0.1)
        assert not task.done(), "the loop ended"
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def test_a_quiet_chat_writes_nothing_and_a_line_wakes_it():
    async def body():
        fn, seen, _ns = outbound([])
        await let_run(fn, [lambda: None])
        assert seen.reads == [10] and seen.saves == []
        fn, seen, _ns = outbound([])
        await let_run(fn, [seen.wake.set])
        assert seen.reads == [10, 10] and seen.saves == []
    asyncio.run(body())


def test_without_a_signal_it_still_reads_after_the_idle_time():
    async def body():
        fn, seen, ns = outbound([])
        ns["_TWITCH_OUT_IDLE_S"] = 0.02
        await let_run(fn, [])
        assert len(seen.reads) >= 2 and seen.saves == []
    asyncio.run(body())


def test_a_line_is_sent_and_its_place_is_kept():
    async def body():
        fn, seen, _ns = outbound([[{"id": 11, "message": "hello", "source": "ingame"}]])
        await let_run(fn, [])
        assert seen.sent == ["hello"] and seen.saves and set(seen.saves) == {11}
        # a skipped line moves the place too, and that is written once
        fn, seen, _ns = outbound([[{"id": 12, "message": "x", "source": "twitch"}]])
        await let_run(fn, [])
        assert seen.sent == [] and seen.saves == [12]
    asyncio.run(body())


def test_every_chat_line_on_the_socket_gives_the_signal():
    async def body():
        wake = asyncio.Event()

        class Socket:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *_a):
                return False

            async def __aiter__(self):
                yield SimpleNamespace(type="text", json=lambda: {"source": "discord", "message": "hi"})
                await asyncio.Event().wait()

        async def nothing(*_a):
            return None
        ns = {"asyncio": asyncio, "API_BASE_URL": "http://t", "_last_relayed_ts": "t", "_twitch_out_wake": wake,
              "http_session": SimpleNamespace(ws_connect=lambda *a, **k: Socket()),
              "aiohttp": SimpleNamespace(WSMsgType=SimpleNamespace(TEXT="text")),
              "_catchup_ingame_since": nothing, "_forward_ingame_to_discord": nothing, "print": lambda *a, **k: None}
        await let_run(load(ns, "chat_ws_listener"), [])
        assert wake.is_set()
    asyncio.run(body())
