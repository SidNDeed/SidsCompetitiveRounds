"""A Discord bot that can be stopped at a named point and started again.

One World is what outlives the bot: the channels and what was posted in them,
the members and their roles, the folder of its memory. bot_process() is one
process of the bot over that world: the bot's own functions, lifted from
discord_bot.py (discord_collection_harness.lift), with their module variables
fresh. A stop is Killed, a BaseException, so no `except Exception` of the bot
swallows it, as none swallows a real kill.

The rig runs over the code before the memory existed as well: a name that is
not in the file is left out of the lift, and each process runs its before_loop
functions, which is where that code marked what it found. So a test that is
red there is red because of what was posted, not because of a missing name."""

import ast
import sys
import urllib.parse
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import discord_collection_harness as H

if str(H.BACKEND) not in sys.path:
    sys.path.append(str(H.BACKEND))

import bot_memory  # noqa: E402


class Killed(BaseException):
    """The process ends here."""


class Forbidden(Exception):
    pass


class NotFound(Exception):
    pass


class Embed:
    def __init__(self, title=None, description=None, color=None, **kw):
        self.title, self.description, self.color = title, description, color
        self.fields, self.footer, self.timestamp = [], None, None

    def add_field(self, *, name, value, inline=True):
        self.fields.append((name, value))
        return self

    def set_footer(self, *, text):
        self.footer = text
        return self

    def to_dict(self):
        return {"title": self.title, "description": self.description, "color": self.color,
                "fields": self.fields, "footer": self.footer}

    def copy(self):
        out = Embed(self.title, self.description, self.color)
        out.fields, out.footer, out.timestamp = list(self.fields), self.footer, self.timestamp
        return out


class Channel:
    """Records what Discord took. `fail` is a list of what the next sends do
    instead: an exception to raise (Killed: the stop before the send)."""

    def __init__(self, cid):
        self.id, self.sent, self.fail, self.last_message_id = cid, [], [], None

    async def send(self, content=None, *, embed=None, embeds=None, **kw):
        if self.fail:
            what = self.fail.pop(0)
            if what is not None:
                raise what
        self.sent.append(SimpleNamespace(content=content, embed=embed, embeds=embeds))
        return SimpleNamespace(id=9000 + len(self.sent))


class Role:
    def __init__(self, name):
        self.name = name


class Member:
    """`fail` as Channel.fail, for each role call; `after` is raised once the
    call has reached Discord."""

    def __init__(self, did, *roles):
        self.id, self.display_name = int(did), f"member {did}"
        self.roles = [Role(r) for r in roles]
        self.fail, self.after, self.calls = [], [], []

    def names(self):
        return sorted(r.name for r in self.roles)

    async def _call(self, change):
        if self.fail:
            what = self.fail.pop(0)
            if what is not None:
                raise what
        change()
        if self.after:
            what = self.after.pop(0)
            if what is not None:
                raise what

    async def add_roles(self, *roles, reason=None):
        def change():
            self.calls.append(("add", tuple(r.name for r in roles)))
            self.roles += [r for r in roles if r.name not in self.names()]
        await self._call(change)

    async def remove_roles(self, *roles, reason=None):
        def change():
            gone = {r.name for r in roles}
            self.calls.append(("remove", tuple(sorted(gone))))
            self.roles = [r for r in self.roles if r.name not in gone]
        await self._call(change)


class Guild:
    def __init__(self, gid, channels=(), roles=(), members=()):
        self.id, self.name = gid, f"server {gid}"
        self.channels = {c.id: c for c in channels}
        self.roles = [Role(r) for r in roles]
        self.members = {m.id: m for m in members}

    def get_channel(self, cid):
        return self.channels.get(cid)

    def get_member(self, uid):
        return None                     # nothing cached: the bot starts without its members

    async def fetch_member(self, uid):
        if uid not in self.members:
            raise NotFound(uid)
        return self.members[uid]


class Bot:
    """`dms` records what each user got; `dm_fail` maps a user id to what the
    next messages to that user do instead."""

    def __init__(self, guilds, channels=()):
        self.guilds = list(guilds)
        self.channels = {c.id: c for g in self.guilds for c in g.channels.values()}
        self.channels.update({c.id: c for c in channels})
        self.dms, self.dm_fail = [], {}
        self.user = SimpleNamespace(id=1)

    async def wait_until_ready(self):
        return None

    def get_channel(self, cid):
        return self.channels.get(cid)

    async def fetch_channel(self, cid):
        raise NotFound(cid)

    def get_user(self, uid):
        bot = self

        async def send(content=None, **kw):
            todo = bot.dm_fail.get(uid) or []
            if todo:
                what = todo.pop(0)
                if what is not None:
                    raise what
            bot.dms.append((uid, content))
        return SimpleNamespace(id=uid, send=send)

    async def fetch_user(self, uid):
        return self.get_user(uid)

    def dms_to(self, uid):
        return [text for who, text in self.dms if who == int(uid)]


class Once:
    """What Discord documents for a message with a nonce, laid over a world's
    sends: a second one of the same author with the nonce of an earlier one is
    not made, the first is the answer. The rule goes by author, so one Once
    stands over every channel and user of the bot.

    `lose` is how many of the next answers do not come back although the
    message stands. `nonces` is what each send brought, None for none."""

    def __init__(self, *channels, bot=None, lose=0):
        self.first, self.nonces, self.lose = {}, [], lose
        for channel in channels:
            channel.send = self.over(channel.send)
        if bot is not None:
            known = bot.get_user

            def get_user(uid):
                user = known(uid)
                user.send = self.over(user.send)
                return user
            bot.get_user = get_user

    def over(self, send):
        async def once(*a, nonce=None, **kw):
            self.nonces.append(nonce)
            if nonce is None or nonce not in self.first:
                self.first[nonce] = await send(*a, nonce=nonce, **kw)
            if self.lose:
                self.lose -= 1
                raise RuntimeError("the answer was lost")
            return self.first[nonce]
        return once


class Memory(bot_memory.BotMemory):
    """The bot's store on the test's folder, and the two stops around a mark:
    kill_before / kill_after hold a piece of an entry's id, or (piece, value);
    the process ends just before, or just after, such an entry is written."""

    def __init__(self, folder, *, mounted=True, now=None, **kw):
        self.logs, self.kill_before, self.kill_after = [], None, None
        if now is not None:
            kw["now"] = now
        super().__init__(folder, log=self.logs.append, ismount=lambda p: mounted, **kw)

    @staticmethod
    def _is(point, key, value):
        if point is None:
            return False
        piece, wanted = point if isinstance(point, tuple) else (point, value)
        return piece in str(key) and value == wanted

    def put(self, section, key, value):
        if self._is(self.kill_before, key, value):
            raise Killed(f"before {key}")
        out = super().put(section, key, value)
        if self._is(self.kill_after, key, value):
            raise Killed(f"after {key}")
        return out


def names_of(source):
    out = set()
    for node in ast.parse(source).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out.add(node.name)
        elif isinstance(node, ast.Assign):
            out |= {t.id for t in node.targets if isinstance(t, ast.Name)}
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            out.add(node.target.id)
    return out


_SOURCE = H.bot_source()
_NAMES = names_of(_SOURCE)


def bot_process(bot, api, memory, *, funcs, assigns, before=(), extra=None):
    """One process of the bot: `funcs` and `assigns` it lifts (those the file
    has), `before` the before_loop functions it runs at its start."""
    ns = {"bot": bot, "_memory": memory, "timedelta": timedelta, "urllib": urllib,
          "discord": SimpleNamespace(
              Embed=Embed, Forbidden=Forbidden, NotFound=NotFound, HTTPException=Exception, Guild=object,
              Color=SimpleNamespace(gold=lambda: "gold", green=lambda: "green", purple=lambda: "purple"),
              AllowedMentions=SimpleNamespace(none=lambda: "none"),
              utils=SimpleNamespace(
                  escape_markdown=lambda s, **k: str(s),
                  get=lambda items, name: next((i for i in items if i.name == name), None)))}
    ns.update(extra or {})
    rig = H.BotRig(api, funcs=set(funcs) & _NAMES, assigns=set(assigns) & _NAMES, extra=ns, source=_SOURCE)
    rig.bot, rig.memory = bot, memory
    for name in before:
        if name in _NAMES:
            H.run(rig.ns[name]())
    return rig


def tick(rig, name):
    """One round of a loop; True when the process was stopped in it."""
    try:
        H.run(rig.ns[name]())
    except Killed:
        return True
    return False


def ago(minutes):
    return datetime.now(timezone.utc) - timedelta(minutes=minutes)
