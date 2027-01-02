"""What the Discord bot has already said and done, kept across a rebuild.

The bot's container is replaced at every deploy, so anything it remembers in
process memory alone starts empty: some posts go out twice, others never. This
module keeps one small file on the folder that outlives the container
(docker-compose.yml mounts ./bot-state at /opt/bot-state).

The file holds named SECTIONS; a section holds entries id -> [time, value].
A mark is an entry whose value is True. Entries older than the section's
keep time (KEEP_DAYS unless the caller says otherwise) go out at a write.

FIRST START. A section the file does not hold has never been started:
known() is False, and the caller marks what is there now and posts nothing
old. That is the state after the first deploy, after a file that could not be
read, and at every start on a folder that is not durable.

A FILE THAT CANNOT BE READ (torn, another shape) is renamed beside itself with
the time in its name, one loud line is logged, and every section is a first
start.

A FOLDER THAT IS NOT DURABLE (missing, not a mount point, not writable at the
start) never stops the bot: one loud line, `durable` is False, and the marks
live in this process only. A folder that is not a mount point is the
container's own layer, which a rebuild deletes; a file there would only look
durable, so none is written.

A WRITE is the whole file: a temporary file, fsync, os.replace. One that fails
after the start is logged once, the entry stays in memory, and the next write
or flush() tries again. put() and mark() answer whether the entry is on disk.

BETWEEN A SEND AND ITS MARK the bot can be stopped, or the answer lost: the
message goes out again. nonce() names it the same at both tries, for Discord
to make one of them.

Every method is synchronous and awaits nothing, so on the bot's one event loop
no two of them interleave. One process owns the file; two bots over the same
folder would overwrite each other's marks.
"""

import hashlib
import json
import os
import time

FILE_NAME = "bot_memory.json"
KEEP_DAYS = 45
_DAY_S = 86400.0


class BotMemory:
    def __init__(self, folder, *, keep_days=None, now=time.time, log=print, ismount=os.path.ismount):
        self.folder = str(folder)
        self.path = os.path.join(self.folder, FILE_NAME)
        self.durable = False
        self._keep = dict(keep_days or {})     # section -> days, for a section that keeps less than KEEP_DAYS
        self._now, self._log = now, log
        self._sections = {}                    # section -> {id: [time, value]}
        self._dirty = False
        self._failing = False
        if not ismount(self.folder):
            self._log(f"[BOT-MEMORY] NOT DURABLE: {self.folder} is missing or not a mounted volume -- "
                      "the bot runs, and forgets what it has posted at the next rebuild")
            return
        self.durable = True
        self._sections = self._read()
        if not self._write():
            # Read but not writable: marks of this process could never be
            # kept, so what the file says would grow old behind the bot's
            # back. Memory only, from an empty start.
            self.durable, self._sections, self._failing = False, {}, False
            self._log(f"[BOT-MEMORY] NOT DURABLE: {self.folder} is not writable -- "
                      "the bot runs, and forgets what it has posted at the next rebuild")
            return
        count = sum(len(items) for items in self._sections.values())
        self._log(f"[BOT-MEMORY] {self.path}: {len(self._sections)} section(s), {count} entr(ies)")

    # -- the file -------------------------------------------------------------

    def _read(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return self._checked(data)
        except FileNotFoundError:
            return {}
        except Exception as ex:
            aside = f"{self.path}.unreadable-{int(self._now())}"
            try:
                os.replace(self.path, aside)
                where = f"put aside as {aside}"
            except OSError as ex2:
                where = f"and could not be put aside ({type(ex2).__name__}: {ex2})"
            self._log(f"[BOT-MEMORY] UNREADABLE: {self.path} ({type(ex).__name__}: {ex}), {where} -- "
                      "this start counts as a first start: nothing old is posted")
            return {}

    @staticmethod
    def _checked(data):
        """The sections of a file of this module's shape; anything else raises."""
        sections = data["sections"]
        out = {}
        for name, items in sections.items():
            out[name] = {}
            for key, (when, value) in items.items():
                if isinstance(when, bool) or not isinstance(when, (int, float)):
                    raise ValueError(f"entry {key!r} of section {name!r} has no time")
                out[name][key] = [when, value]
        return out

    def _write(self):
        if not self.durable:
            return False
        now = self._now()
        for name, items in self._sections.items():
            oldest = now - self._keep.get(name, KEEP_DAYS) * _DAY_S
            for key in [k for k, (when, _value) in items.items() if when < oldest]:
                del items[key]
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"version": 1, "sections": self._sections}, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
        except Exception as ex:
            self._dirty = True
            if not self._failing:
                self._failing = True
                self._log(f"[BOT-MEMORY] WRITE FAILED: {self.path} ({type(ex).__name__}: {ex}) -- "
                          "kept in this process, tried again with the next write")
            return False
        if self._failing:
            self._log(f"[BOT-MEMORY] {self.path} can be written again")
        self._dirty = self._failing = False
        return True

    # -- what the bot asks ------------------------------------------------------

    def known(self, section):
        """Whether this section was ever started. False = first start."""
        return section in self._sections

    def start(self, section, ids=()):
        """Start the section with `ids` marked, in one write."""
        items = self._sections.setdefault(section, {})
        now = self._now()
        for key in ids:
            items[str(key)] = [now, True]
        return self._write()

    def has(self, section, key):
        return str(key) in self._sections.get(section, {})

    def get(self, section, key, default=None):
        entry = self._sections.get(section, {}).get(str(key))
        return default if entry is None else entry[1]

    def put(self, section, key, value):
        """Keep `value` (a string, a number, True, or a list of those) under
        `key`; True when it is on disk. The same value written less than a day
        ago is not written again, so a caller may put what it sees on every
        tick, and an entry that is still seen never grows old."""
        items = self._sections.setdefault(section, {})
        entry, now = items.get(str(key)), self._now()
        if entry is not None and entry[1] == value and 0 <= now - entry[0] < _DAY_S and not self._dirty:
            return self.durable
        items[str(key)] = [now, value]
        return self._write()

    def keep(self, section, prefix):
        """Hold every entry whose id begins with `prefix` as if written today
        (at most one write a day), so what is still in use does not go out
        with its keep time."""
        now, aged = self._now(), False
        for key, entry in self._sections.get(section, {}).items():
            if key.startswith(prefix) and now - entry[0] >= _DAY_S:
                entry[0], aged = now, True
        if aged:
            self._write()

    def items(self, section):
        """(id, value) of every entry of the section."""
        return [(key, value) for key, (_when, value) in self._sections.get(section, {}).items()]

    def drop(self, section, *keys):
        """Forget the named entries, in one write; True when the file does not
        hold them either."""
        items = self._sections.get(section, {})
        if all([items.pop(str(key), None) is None for key in keys]):     # a list: every key goes
            return self.durable and not self._dirty
        return self._write()

    def mark(self, section, key):
        return self.put(section, key, True)

    @staticmethod
    def nonce(section, key):
        """The nonce of the message a mark stands for: the same text at every
        try, in every process, another one for every other key. discord.py
        sends a nonce with `enforce_nonce`, and Discord documents that a
        second message of the same author with the nonce of one a few minutes
        old is not made: the first one is the answer. So a message that is
        sent again because the answer to the first try was lost stands once.
        The rule goes by author, not by channel: a key names the server or
        the person where one mark covers several. At most 25 characters."""
        return hashlib.sha256(f"{section}/{key}".encode("utf-8")).hexdigest()[:24]

    def flush(self):
        """Write again what a failed write left in memory only."""
        return self._write() if self._dirty else self.durable


class KeptIds(dict):
    """A map key -> message id (or True) that a restart reads back: a dict whose
    `d[key] = id`, `d.pop(key)`, `del d[key]` and `d.forget(keys)` are written
    to `memory` as well. A key is a text, a number, or a tuple of those; the
    store holds its JSON text. Every other way of changing a dict would change
    this process's copy alone, so it raises."""

    def __init__(self, memory, section):
        super().__init__()
        self._memory, self._section = memory, section
        for text, value in memory.items(section):
            try:
                key = json.loads(text)
                super().__setitem__(tuple(key) if isinstance(key, list) else key, value)
            except (ValueError, TypeError):     # not one of ours: the bot starts without it
                continue

    def __setitem__(self, key, value):
        super().__setitem__(key, value)
        self._memory.put(self._section, json.dumps(key), value)

    def pop(self, key, *default):
        self._memory.drop(self._section, json.dumps(key))
        return super().pop(key, *default)

    def __delitem__(self, key):
        super().__delitem__(key)
        self._memory.drop(self._section, json.dumps(key))

    def forget(self, keys):
        """Drop several entries in one write; a key that is not there is no error."""
        keys = list(keys)
        for key in keys:
            super().pop(key, None)
        self._memory.drop(self._section, *[json.dumps(key) for key in keys])

    def nonce(self, key):
        """BotMemory.nonce of the message this entry will stand for."""
        return self._memory.nonce(self._section, json.dumps(key))

    def _not_written(self, *args, **kw):
        raise TypeError("KeptIds: this change would not reach the file; "
                        "use d[key] = id, d.pop(key), del d[key] or d.forget(keys)")

    clear = update = setdefault = popitem = __ior__ = _not_written
