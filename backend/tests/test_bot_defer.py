"""Every command tells Discord it is working before it waits for anything.

Discord gives a slash command up 3 s after it was typed and shows "the
application did not respond". /link, /chatlockdown, /mail relay, /lb, /rank,
/stats, /mystats and /cards asked the server first and acknowledged after, or
never. The last test reads every command of the bot, so a new one cannot
forget it.

Red on the old code: test_the_wait_is_shown_before_the_server_is_asked for the
eight commands, and the census."""

import ast
import re
import typing
from types import SimpleNamespace

import pytest

import discord_collection_harness as H

SLOW = 5.0
FUNCS = {"_api_read", "api_get", "api_post", "_maybe_defer", "cmd_rank", "cmd_stats", "cmd_mystats", "cmd_cards",
         "cmd_leaderboard", "cmd_link", "cmd_mail_relay", "cmd_chatlockdown"}
STATS = {"steam_id": "S1", "display_name": "P", "rating": 1500.0}


class Slow:
    """An api that takes 5 s for each answer and notes, at each request, how
    often the command had already told Discord that it is working."""

    def __init__(self):
        self.defers_at_call, self.rig = [], None

    async def __call__(self, call):
        self.defers_at_call.append(len(self.rig.defers))
        if call.path.startswith("/players/by-discord/"):
            return H.Reply(404, json={"detail": "not found"}, delay=SLOW)
        if call.path.startswith("/leaderboard"):
            return H.Reply(200, json={"entries": None}, delay=SLOW)
        if call.path.startswith("/cards"):
            return H.Reply(200, json=[], delay=SLOW)
        if call.path == "/players/link-discord":
            return H.Reply(404, json={"detail": "no such code"}, delay=SLOW)
        return H.Reply(200, json={"ok": True}, delay=SLOW)


def rig(api):
    r = H.BotRig(api, funcs=FUNCS, assigns={"API_NO_ANSWER"}, extra={
        "Literal": typing.Literal, "LB_ACTIVE_DAYS": 90, "CHAT_CHAN_BY_LANG": {"global": 7}, "CHAT_CHANNEL_ID": 7,
        "bot": SimpleNamespace(get_channel=lambda cid: SimpleNamespace(id=cid)),
        "_chat_mod_perms_ok": lambda ch, user: True})
    api.rig = r
    return r


def ctx_of(r):
    ctx = r.ctx(1, slash=True)
    ctx.reply = ctx.send
    return ctx


COMMANDS = [("cmd_rank", ()), ("cmd_stats", ()), ("cmd_mystats", ()), ("cmd_cards", ()), ("cmd_leaderboard", ()),
            ("cmd_link", ("abc123",)), ("cmd_mail_relay", ("on",)), ("cmd_chatlockdown", ("on",))]


@pytest.mark.parametrize("cmd,args", COMMANDS, ids=[c for c, _a in COMMANDS])
def test_the_wait_is_shown_before_the_server_is_asked(cmd, args):
    api = Slow()
    r = rig(api)
    H.run(r.ns[cmd](ctx_of(r), *args))
    assert api.defers_at_call and set(api.defers_at_call) == {1}, api.defers_at_call
    assert len(r.sent) == 1                                         # and the answer still comes, once
    assert all(c.total == 8.0 for c in r.calls)


def test_only_the_lockdown_waits_in_private():
    for cmd, args in COMMANDS:
        api = Slow()
        r = rig(api)
        H.run(r.ns[cmd](ctx_of(r), *args))
        assert r.defers == ([{"ephemeral": True}] if cmd == "cmd_chatlockdown" else [{}]), cmd


def test_a_link_answer_that_was_lost_names_the_next_step():
    async def handler(call):
        return H.Reply(200, json={}, delay=9.0)
    r = rig(handler_of(handler))
    H.run(r.ns["cmd_link"](ctx_of(r), "abc123"))
    [text] = r.texts()
    assert "did not answer" in text and "may be linked already" in text and "`/rank`" in text
    assert r.calls[0].total == 8.0


def handler_of(fn):
    class _H:
        rig = None

        async def __call__(self, call):
            return await fn(call)
    return _H()


def test_a_post_without_a_time_of_its_own_is_bounded():
    async def handler(call):
        return H.Reply(200, json={"ok": 1}, delay=9.0 if call.path == "/slow" else 0.0)
    r = rig(handler_of(handler))
    assert H.run(r.ns["api_post"]("/slow")) is None
    assert H.run(r.ns["api_post"]("/fast", params={"a": 1}, timeout=20)) == {"ok": 1}
    assert [c.total for c in r.calls] == [8.0, 20]


# -- the census ------------------------------------------------------------------

COMMAND = re.compile(r"\.(hybrid_command|hybrid_group|command|context_menu)\(")
WAITS = {"api_get", "_api_read", "api_post", "_pc_api", "_pc_api_bytes", "ClientSession",
         "fetch_channel", "fetch_member", "fetch_user", "add_roles", "remove_roles"}
TELLS = {"_maybe_defer", "defer"}


def first_event(fn, funcs, seen=()):
    """What a command does first, in the order of its text: "tells" Discord,
    "waits" for somebody, or None. A call of one of the bot's own coroutines
    is followed."""
    calls = sorted((n for n in ast.walk(fn) if isinstance(n, ast.Call)), key=lambda n: (n.lineno, n.col_offset))
    for call in calls:
        f = call.func
        name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
        if name in TELLS:
            return "tells"
        if name in WAITS or (isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name)
                             and f.value.id == "http_session" and name in ("get", "post", "delete")):
            return "waits"
        if isinstance(f, ast.Name) and name in funcs and name not in seen:
            inner = first_event(funcs[name], funcs, (*seen, name))
            if inner:
                return inner
    return None


def census(source):
    tree = ast.parse(source)
    funcs = {n.name: n for n in tree.body if isinstance(n, ast.AsyncFunctionDef)}
    commands = [n for n in funcs.values() if any(COMMAND.search(ast.unparse(d)) for d in n.decorator_list)]
    return {n.name: first_event(n, funcs) for n in commands}


def test_every_command_of_the_bot_acknowledges_before_it_waits():
    found = census(H.bot_source())
    assert len(found) >= 30 and {c for c, _a in COMMANDS} <= set(found)
    assert sorted(name for name, first in found.items() if first == "waits") == []


def test_the_census_finds_a_command_that_forgot():
    planted = H.bot_source() + (
        '\n\n@bot.hybrid_command(name="planted")\nasync def cmd_planted(ctx):\n    await _planted_read(ctx)\n'
        '\n\nasync def _planted_read(ctx):\n    data = await api_get("/x")\n    await _maybe_defer(ctx)\n')
    assert census(planted)["cmd_planted"] == "waits"
