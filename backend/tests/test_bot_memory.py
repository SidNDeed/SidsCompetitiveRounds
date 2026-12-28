"""backend/bot_memory.py: what the Discord bot keeps across a rebuild.

The bot's container is replaced at every deploy. These rows pin the store it
remembers in: a restart reads back what was written, a file that cannot be
read is put aside and counts as a first start, a folder that would not outlive
the container is refused with one loud line while the bot runs on, and a write
is whole or not there at all.

No Discord, no database, no bot source but two reads: that Dockerfile.bot
copies every module of backend/ the bot imports, and that the folder the bot
names is the one docker-compose.yml mounts."""

import ast
import json
import os
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
if str(BACKEND) not in sys.path:
    sys.path.append(str(BACKEND))

import bot_memory  # noqa: E402

DAY = 86400.0


class Clock:
    def __init__(self, now=1_800_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


def store(folder, *, clock=None, mounted=True, keep_days=None):
    logs = []
    m = bot_memory.BotMemory(folder, now=clock or Clock(), log=logs.append,
                             ismount=lambda p: mounted, keep_days=keep_days)
    m.logs = logs
    return m


def file_of(folder):
    return Path(folder) / "bot_memory.json"


def loud(m, word):
    return [ln for ln in m.logs if word in ln]


def test_a_restart_reads_back_marks_values_and_started_sections(tmp_path):
    first = store(tmp_path)
    assert not first.known("results") and not first.known("empty")
    assert first.start("results", ["a", "b"]) is True
    assert first.start("empty") is True
    assert first.mark("results", "c") is True
    assert first.put("results", "goal", "x2") is True
    second = store(tmp_path)
    assert second.durable and second.known("results") and second.known("empty")
    assert [second.has("results", k) for k in ("a", "b", "c", "d")] == [True, True, True, False]
    assert second.get("results", "goal") == "x2" and second.get("results", "none") is None
    assert not second.known("another")


@pytest.mark.parametrize("content", [
    "", "{", '{"version": 1, "sections": {"results": {"a": [1800000000.0, tr', "[]", "{}",
    '{"sections": []}', '{"sections": {"results": ["a"]}}', '{"sections": {"results": {"a": 5}}}',
    '{"sections": {"results": {"a": ["today", true]}}}',
])
def test_a_file_that_cannot_be_read_is_put_aside_and_counts_as_a_first_start(tmp_path, content):
    file_of(tmp_path).write_text(content, encoding="utf-8")
    m = store(tmp_path)
    assert m.durable and not m.known("results")
    assert len(loud(m, "UNREADABLE")) == 1
    aside = [p for p in tmp_path.iterdir() if ".unreadable-" in p.name]
    assert [p.read_text(encoding="utf-8") for p in aside] == [content]
    # the store works from there, and the next start reads it
    assert m.start("results", ["a"]) is True
    again = store(tmp_path)
    assert again.has("results", "a") and loud(again, "UNREADABLE") == []


def test_a_folder_that_is_not_a_mount_is_not_used_and_the_bot_runs_on(tmp_path):
    m = store(tmp_path, mounted=False)
    assert not m.durable and len(loud(m, "NOT DURABLE")) == 1
    assert m.start("results", ["a"]) is False and m.mark("results", "b") is False
    assert m.has("results", "a") and m.has("results", "b")      # in this process it remembers
    assert list(tmp_path.iterdir()) == []                       # and nothing only looks durable
    assert not store(tmp_path, mounted=False).known("results")  # the next start is a first start


def test_a_missing_folder_does_not_stop_the_bot(tmp_path):
    m = store(tmp_path / "gone", mounted=True)
    assert not m.durable and len(loud(m, "NOT DURABLE")) == 1
    m.start("results")
    m.mark("results", "a")
    assert m.has("results", "a")


def test_a_folder_that_cannot_be_written_at_the_start_counts_as_not_durable(tmp_path, monkeypatch):
    """The old file is readable, but nothing new could be kept beside it: the
    bot starts from nothing instead of from marks that only grow older."""
    store(tmp_path).start("results", ["a"])
    with monkeypatch.context() as mp:
        mp.setattr(bot_memory.os, "replace", _refuse)
        m = store(tmp_path)
        assert not m.durable and not m.known("results")
        assert len(loud(m, "NOT DURABLE")) == 1
        assert m.start("results") is False


def _refuse(*a, **k):
    raise OSError(28, "No space left on device")


def test_a_write_that_fails_later_is_loud_once_kept_and_written_again(tmp_path, monkeypatch):
    m = store(tmp_path)
    m.start("results", ["a"])
    before = file_of(tmp_path).read_text(encoding="utf-8")
    with monkeypatch.context() as mp:
        mp.setattr(bot_memory.os, "replace", _refuse)
        assert m.mark("results", "b") is False and m.mark("results", "c") is False
        assert m.has("results", "b") and m.has("results", "c")
        assert m.flush() is False
        assert len(loud(m, "WRITE FAILED")) == 1
    assert file_of(tmp_path).read_text(encoding="utf-8") == before
    assert not store(tmp_path).has("results", "b")
    assert m.flush() is True
    again = store(tmp_path)
    assert again.has("results", "b") and again.has("results", "c")


def test_a_write_cut_in_the_middle_leaves_the_old_file_whole(tmp_path, monkeypatch):
    m = store(tmp_path)
    m.start("results", ["a"])

    def half(data, f, **k):
        text = json.dumps(data)
        f.write(text[:len(text) // 2])
        f.flush()
        raise OSError(5, "cut")
    with monkeypatch.context() as mp:
        mp.setattr(bot_memory.json, "dump", half)
        assert m.mark("results", "b") is False
    again = store(tmp_path)
    assert again.has("results", "a") and loud(again, "UNREADABLE") == []


def test_entries_go_out_after_45_days_or_after_the_sections_own_time(tmp_path):
    clock = Clock()
    m = store(tmp_path, clock=clock, keep_days={"short": 7})
    m.start("long", ["old"])
    m.start("short", ["old"])
    clock.now += 6 * DAY
    m.mark("short", "new")
    assert m.has("short", "old")
    clock.now += 2 * DAY           # day 8
    m.mark("long", "day 8")
    assert not m.has("short", "old") and m.has("short", "new") and m.has("long", "old")
    clock.now += 36 * DAY          # day 44
    m.mark("long", "day 44")
    assert m.has("long", "old")
    clock.now += 2 * DAY           # day 46
    m.mark("long", "day 46")
    assert not m.has("long", "old") and m.has("long", "day 8")
    assert m.known("short")        # a section whose entries all went out stays started
    assert store(tmp_path, clock=clock).known("short")


def test_what_is_still_in_use_can_be_kept(tmp_path):
    clock = Clock()
    m = store(tmp_path, clock=clock)
    m.start("tournaments", ["t1:locked", "t1:locked:s1", "t2:locked"])
    for _day in range(60):
        clock.now += DAY
        m.keep("tournaments", "t1:")
        m.mark("tournaments", "tick")
    assert m.has("tournaments", "t1:locked") and m.has("tournaments", "t1:locked:s1")
    assert not m.has("tournaments", "t2:locked")


def test_the_same_value_is_not_written_again_on_the_same_day(tmp_path, monkeypatch):
    clock, writes = Clock(), []
    m = store(tmp_path, clock=clock)
    m.start("tournaments")
    real = os.replace
    monkeypatch.setattr(bot_memory.os, "replace", lambda a, b: (writes.append(b), real(a, b))[1])
    for value in ("voting", "voting", "voting", "locked", "locked"):
        assert m.put("tournaments", "t1:status", value) is True
    assert len(writes) == 2
    clock.now += DAY + 1
    m.put("tournaments", "t1:status", "locked")
    assert len(writes) == 3


def test_an_entry_can_be_dropped_and_stays_dropped(tmp_path):
    m = store(tmp_path)
    m.start("posts", ["a", "b"])
    assert m.drop("posts", "a") is True and m.drop("posts", "never there") is True
    assert m.items("posts") == [("b", True)] and m.items("no section") == []
    assert store(tmp_path).items("posts") == [("b", True)]


def test_a_map_of_message_ids_is_read_back_with_its_own_keys(tmp_path):
    """A text, and pairs of a text and a number or two texts, as the bet posts
    use them; a key that went out does not come back."""
    kept = bot_memory.KeptIds(store(tmp_path), "posts")
    assert kept == {}
    kept["s1"] = 11
    kept[("lobby", 2)] = 12
    kept[("ffa", "lobby")] = 13
    kept["s2"] = 14
    assert kept.pop("s2") == 14 and kept.pop("s2", None) is None
    kept["s1"] = 15
    again = bot_memory.KeptIds(store(tmp_path), "posts")
    assert again == {"s1": 15, ("lobby", 2): 12, ("ffa", "lobby"): 13}
    assert bot_memory.KeptIds(store(tmp_path), "other") == {}


# Every way a dict can be changed: what it does here, and whether the map takes it.
WAYS = {
    "__setitem__": (lambda d: d.__setitem__("s9", 9), True),
    "__delitem__": (lambda d: d.__delitem__("s1"), True),
    "pop": (lambda d: d.pop("s1"), True),
    "forget": (lambda d: d.forget(["s1", "never there"]), True),
    "clear": (lambda d: d.clear(), False),
    "update": (lambda d: d.update({"s9": 9}), False),
    "setdefault": (lambda d: d.setdefault("s9", 9), False),
    "popitem": (lambda d: d.popitem(), False),
    "__ior__": (lambda d: d.__ior__({"s9": 9}), False),
}
# What a dict has beside them changes nothing of the map itself.
READS = {"__class_getitem__", "__contains__", "__getitem__", "__iter__", "__len__", "__or__", "__reversed__",
         "__ror__", "copy", "fromkeys", "get", "items", "keys", "values"}


def test_the_list_of_ways_to_change_the_map_is_whole():
    assert set(dir(dict)) - set(dir(object)) - READS == set(WAYS) - {"forget"}


@pytest.mark.parametrize("way", sorted(WAYS))
def test_a_change_of_the_map_reaches_the_file_or_raises(tmp_path, way):
    """A way that changed this process's copy alone would be gone, or back,
    at the next start, and nothing would say so."""
    kept = bot_memory.KeptIds(store(tmp_path), "posts")
    kept["s1"], kept["s2"] = 11, 12
    before = dict(kept)
    change, taken = WAYS[way]
    if taken:
        change(kept)
        assert kept != before
    else:
        with pytest.raises(TypeError):
            change(kept)
        assert kept == before
    assert bot_memory.KeptIds(store(tmp_path), "posts") == kept


def test_several_entries_go_out_in_one_write(tmp_path, monkeypatch):
    kept, writes = bot_memory.KeptIds(store(tmp_path), "posts"), []
    for n in range(20):
        kept[n] = True
    real = os.replace
    monkeypatch.setattr(bot_memory.os, "replace", lambda a, b: (writes.append(b), real(a, b))[1])
    kept.forget(n for n in range(19))
    assert kept == {19: True} and len(writes) == 1
    kept.forget([])
    kept.forget(["never there"])
    assert len(writes) == 1
    assert bot_memory.KeptIds(store(tmp_path), "posts") == {19: True}


def test_a_second_process_over_the_folder_overwrites_the_first_ones_marks(tmp_path):
    """One process owns the file, as the module says. This is what happens when
    two run over it (two bots at once, or the old folder beside a new one),
    written down so that nobody builds on the opposite."""
    first = store(tmp_path)
    first.start("results", ["a"])
    second = store(tmp_path)
    assert first.mark("results", "b") is True and second.mark("results", "c") is True
    again = store(tmp_path)
    assert [again.has("results", k) for k in ("a", "b", "c")] == [True, False, True]


def test_an_id_that_is_no_key_of_the_map_does_not_stop_the_bot(tmp_path):
    m = store(tmp_path)
    m.put("posts", "not json", 1)
    m.put("posts", '{"a": 1}', 2)
    m.put("posts", '"s1"', 3)
    assert bot_memory.KeptIds(m, "posts") == {"s1": 3}


def _bot_tree():
    return ast.parse((BACKEND / "discord_bot.py").read_text(encoding="utf-8"))


# -- the nonce -----------------------------------------------------------------

def test_a_nonce_is_the_same_in_every_process_and_short_enough(tmp_path):
    """The two values are the first 24 digits of a sha256 worked out beside
    this code. Discord documents 25 characters at most."""
    for folder in (tmp_path / "one", tmp_path / "two"):
        folder.mkdir()
        m = store(folder)
        assert m.nonce("gambler-pings", "s1") == "3bb43f04b8c0b79e1233051f"
        assert bot_memory.KeptIds(m, "bet-posts-ffa").nonce(("l1", 2)) == "e6fc483741211ae3ac431f76"
        assert len(m.nonce("section" * 50, "key" * 50)) <= 25


def test_another_message_has_another_nonce(tmp_path):
    m = store(tmp_path)
    keys = [("a", "1"), ("a", "2"), ("b", "1"), ("a", "1:post:7"), ("a", "1:post:8")]
    assert len({m.nonce(section, key) for section, key in keys}) == len(keys)


# The functions whose sends carry no nonce, each with its reason.
ANSWER = "an answer to what a person wrote or pressed: said once, never tried again"
STATE = "a board: the loop finds its own message in the channel again"
ONCE = "noted before the send: at most once"
NO_NONCE = {
    "_handle_ticket_dm": ANSWER, "_ask_which_mail": ANSWER, "_post_mail_reply": ANSWER, "_mailpick_click": ANSWER,
    "_maybe_answer_faq_ingame": ANSWER, "_aer_command": ANSWER,
    "_repost_board_set": STATE, "publish_boards": STATE, "_publish_tournament_board": STATE,
    "poll_queue_beacon": ONCE, "poll_team_queue_beacon": ONCE, "poll_ovt_queue_beacon": ONCE,
    "_booster_ask": "noted before the send; one that failed waits for the next sweep, hours later",
    "poll_ffa_queue_beacon": "noted in this process alone; the same player may search again minutes later",
    "_ping_warn": "a warning to the staff, at most one of a kind at a time",
    "_qdigest_send": "the digest keeps its place at the api, and its text moves with the hour",
    "_qdig_send_fresh": "as _qdigest_send; a post that came too late is deleted and made again",
    "_send_release_chunks_locked": "the release notes keep their place in a file of their own",
    "_noshow_ask_player": "the server's row is the outbox; one whose report was lost is not sent again by this process",
    "_noshow_tell_organizers": "as _noshow_ask_player",
}


def _sends(node, fn=None):
    """(the innermost function, the call) of every X.send(...) but the answers
    to a command (ctx.send, followup.send)."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.Call) and isinstance(child.func, ast.Attribute) and child.func.attr == "send":
            to = ast.unparse(child.func.value)
            if to != "ctx" and not to.endswith("followup"):
                yield fn, child
        yield from _sends(child, child if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else fn)


def _has_nonce(fn, call):
    """By keyword, or in the dict the call spreads."""
    spread = {k.value.id for k in call.keywords if k.arg is None and isinstance(k.value, ast.Name)}
    return any(k.arg == "nonce" for k in call.keywords) or any(
        isinstance(n, ast.Assign) and isinstance(n.value, ast.Dict)
        and any(isinstance(t, ast.Name) and t.id in spread for t in n.targets)
        and any(isinstance(k, ast.Constant) and k.value == "nonce" for k in n.value.keys)
        for n in ast.walk(fn))


def test_every_send_carries_a_nonce_or_is_named_here():
    """A message the bot marks can go out a second time. A new send is red here
    until it has a nonce or a reason."""
    bare = {fn.name for fn, call in _sends(_bot_tree()) if not _has_nonce(fn, call)}
    assert bare == set(NO_NONCE)


def test_a_tournament_message_carries_the_nonce_of_its_own_mark():
    """_dm_done(key, await _dm_user(.., key)), and _announce_in_channel(.., key)
    whose next mark in the text is that key's. With the nonce of another step
    Discord would answer with that step's line, and this one would not stand."""
    fn = next(n for n in ast.walk(_bot_tree()) if isinstance(n, ast.AsyncFunctionDef) and n.name == "poll_tournaments")
    direct, lines, marks = [], [], []
    for call in (n for n in ast.walk(fn) if isinstance(n, ast.Call)):
        name = ast.unparse(call.func)
        if name == "_dm_done":
            sent = call.args[1].value
            direct.append((ast.unparse(call.args[0]), [ast.unparse(a) for a in sent.args[2:]]))
        elif name == "_announce_in_channel":
            lines.append((call.lineno, ast.unparse(call.args[1])))
        elif name == "_memory.mark":
            marks.append((call.lineno, ast.unparse(call.args[1])))
    assert len(direct) == 4 and all(keys == [mark] for mark, keys in direct), direct
    assert len(lines) == 9
    assert [key for _at, key in lines] == [min(m for m in marks if m[0] > at)[1] for at, _key in lines]


# -- the image and the mount ---------------------------------------------------


def test_the_image_holds_every_module_of_ours_the_bot_imports():
    names = set()
    for node in ast.walk(_bot_tree()):
        if isinstance(node, ast.Import):
            names |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names.add(node.module.split(".")[0])
    ours = sorted(n for n in names if (BACKEND / f"{n}.py").is_file())
    assert "bot_memory" in ours
    copied = [ln.split() for ln in (BACKEND / "Dockerfile.bot").read_text(encoding="utf-8").splitlines()
              if ln.startswith("COPY ")]
    missing = [n for n in ours if ["COPY", f"{n}.py", "."] not in copied]
    assert missing == [], f"the bot image would not start: {missing} not copied by Dockerfile.bot"


def test_the_bots_folder_is_the_one_the_compose_file_mounts():
    folders = [node.args[0].value for node in ast.walk(_bot_tree())
               if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "BotMemory"]
    assert folders == ["/opt/bot-state"]
    compose = (BACKEND / "docker-compose.yml").read_text(encoding="utf-8")
    bot = compose[compose.index("\n  bot:\n"):]
    assert "      - ./bot-state:/opt/bot-state\n" in bot
