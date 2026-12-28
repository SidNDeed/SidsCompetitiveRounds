"""A failed call to the api names its route and the kind of the error: a timeout
has no text of its own (discord_bot.api_get, api_post, _api_read, lifted from the file)."""
import ast
import asyncio
import copy
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

BOT = Path(os.environ.get("SCR_BOT_SRC") or Path(__file__).resolve().parents[1] / "discord_bot.py")
TREE = ast.parse(BOT.read_text(encoding="utf-8"))


@pytest.mark.parametrize("name,verb", [("api_get", "GET"), ("api_post", "POST"), ("_api_read", "GET")])
def test_a_timeout_names_the_route_and_itself(name, verb):
    lines = []

    class Slow:
        async def __aenter__(self):
            raise asyncio.TimeoutError()

        async def __aexit__(self, *_a):
            return False
    found = [n for n in TREE.body if isinstance(n, ast.AsyncFunctionDef) and n.name == name]
    assert len(found) == 1
    ns = {"API_BASE_URL": "http://t", "aiohttp": SimpleNamespace(ClientTimeout=lambda **k: None),
          "http_session": SimpleNamespace(get=lambda *a, **k: Slow(), post=lambda *a, **k: Slow()),
          "print": lambda *a, **k: lines.append(" ".join(map(str, a)))}
    exec(compile(ast.Module(body=[copy.deepcopy(found[0])], type_ignores=[]), str(BOT), "exec"), ns)
    assert asyncio.run(ns[name]("/internal/thing?after=5")) in (None, ("no answer", None))
    assert lines == [f"API {verb} error: /internal/thing: TimeoutError: "]
