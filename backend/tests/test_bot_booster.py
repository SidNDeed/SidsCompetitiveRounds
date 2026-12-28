"""Monthly booster gold: everybody who boosts is asked for, each is paid once a
month, and a booster without a linked account is told how to link once.

The fake api keeps one row a member and month, as booster_grants does
(uq_booster_grant_month); test_the_ledger_row_is_unique reads the constraint
in the migration that makes the table."""

import asyncio
import re
import sys
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

import discord_collection_harness as H

if str(H.BACKEND) not in sys.path:
    sys.path.append(str(H.BACKEND))

import bot_memory  # noqa: E402

LINKED, UNLINKED = (1, 2, 3), (8, 9)


class Ledger:
    """The api's side: who is linked, and what was paid. `trouble` lists, per
    request, what goes wrong with the answer."""

    def __init__(self, linked=LINKED):
        self.linked, self.paid, self.asks, self.trouble = set(linked), {}, [], []

    async def __call__(self, call):
        assert call.path == "/internal/booster-grant" and call.total == 8
        who, month = int(call.params["discord_id"]), call.params["month"]
        self.asks.append(who)
        step = self.trouble.pop(0) if self.trouble else None
        if step == "down":
            return H.Reply(503, json={"detail": "starting"})
        if step == "banned":
            return H.Reply(403, json={"detail": "banned"})
        if who not in self.linked:
            body = {"status": "not_linked"}
        elif (who, month) in self.paid:
            body = {"status": "already_granted"}
        else:
            self.paid[(who, month)] = 2000
            body = {"status": "granted", "amount": 2000}
        return H.Reply(200, json=body, delay=9.0 if step == "lost" else 0.0)


class Guild:
    """Members are listed only after the list was asked for, as at a start of
    the bot."""

    def __init__(self, ids, inbox, chunk_fails=False):
        self.chunked, self._ids, self._inbox, self._fails, self.chunks = False, ids, inbox, chunk_fails, 0
        self.send_fails = {}       # member -> the status Discord answers their next message with

    async def chunk(self):
        self.chunks += 1
        if self._fails == "hangs":
            await asyncio.Event().wait()
        if self._fails:
            raise asyncio.TimeoutError()
        self.chunked = True

    @property
    def premium_subscribers(self):
        def member(n):
            async def send(text):
                if n in self.send_fails:
                    raise H._HTTPException(self.send_fails.pop(n))
                self._inbox.append((n, text))
            return SimpleNamespace(id=n, send=send)
        return [member(n) for n in self._ids] if self.chunked else []


def process(folder, ledger, inbox, *, durable=True, ids=LINKED + UNLINKED, month=12, **guild):
    """One process of the bot over `folder`; its sweep as a function."""
    class Now(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, month, 1, 0, 5, tzinfo=timezone.utc)
    memory = bot_memory.BotMemory(folder, log=lambda line: None, ismount=lambda p: durable)
    g = Guild(ids, inbox, **guild)
    rig = H.BotRig(ledger, funcs={"grant_booster_gold", "_booster_ask"},
                   assigns={"_BOOSTER_TOLD", "_MEMBER_LIST_WAIT_S", "_RESULT_REFUSED"},
                   extra={"_memory": memory, "bot": SimpleNamespace(guilds=[g]), "datetime": Now})
    rig.guild = g
    return rig


def sweep(rig):
    H.run(rig.ns["grant_booster_gold"]())
    return rig


def told(inbox):
    return [n for n, text in inbox if "Link your account" in text]


def test_the_first_sweep_after_a_start_reaches_every_booster(tmp_path):
    """Red on the old code: no member was loaded, so nobody was asked for."""
    ledger, inbox = Ledger(), []
    rig = sweep(process(tmp_path, ledger, inbox))
    assert sorted(ledger.paid) == [(n, "2026-12") for n in LINKED] and rig.guild.chunks == 1
    assert [n for n, text in inbox if "Thanks for boosting" in text] == list(LINKED)
    assert any("5 booster(s)" in line for line in rig.logs)
    assert sweep(rig).guild.chunks == 1            # loaded once


def test_a_booster_without_an_account_is_told_once_over_restarts(tmp_path):
    """Red on the old code: told again by every process."""
    ledger, inbox = Ledger(), []
    for _start in range(3):
        sweep(sweep(process(tmp_path, ledger, inbox)))
    assert told(inbox) == list(UNLINKED)


@pytest.mark.parametrize("trouble,then", [(503, [8]), ("disk", [8]), (403, [])])
def test_a_booster_who_could_not_be_told_is_told_by_the_next_sweep(tmp_path, trouble, then):
    """Red without it: the mark that stands before the message stayed, so they
    were never told. 403 is a member with closed messages: not tried again."""
    ledger, inbox = Ledger(), []
    rig = process(tmp_path, ledger, inbox, ids=(8,))
    if trouble == "disk":
        rig.ns["_memory"]._write = lambda: False       # the mark could not be kept, so no message went out
    else:
        rig.guild.send_fails = {8: trouble}
    sweep(rig)
    assert told(inbox) == [] and not rig.guild.send_fails
    vars(rig.ns["_memory"]).pop("_write", None)
    sweep(sweep(rig))
    assert told(inbox) == then
    sweep(process(tmp_path, ledger, inbox, ids=(8,)))
    assert told(inbox) == then


def test_nobody_is_told_where_it_could_not_be_remembered(tmp_path):
    ledger, inbox = Ledger(), []
    sweep(process(tmp_path, ledger, inbox, durable=False))
    assert told(inbox) == [] and len(ledger.paid) == len(LINKED)


def test_gold_is_paid_once_a_month_over_sweeps_and_restarts(tmp_path):
    ledger, inbox = Ledger(), []
    for _start in range(3):
        sweep(sweep(process(tmp_path, ledger, inbox)))
    assert sorted(ledger.paid) == [(n, "2026-12") for n in LINKED]
    assert len([1 for _n, text in inbox if "Thanks" in text]) == len(LINKED)
    sweep(process(tmp_path, ledger, inbox, month=1))
    assert len(ledger.paid) == 2 * len(LINKED)


@pytest.mark.parametrize("trouble", ["down", "lost"])
def test_a_grant_without_an_answer_is_asked_again_in_the_same_sweep(tmp_path, trouble):
    """Red on the old code: the next attempt was twelve hours later. When the
    lost answer had paid, the second one says so and pays nothing."""
    ledger, inbox = Ledger(), []
    ledger.trouble = [trouble]
    sweep(process(tmp_path, ledger, inbox, ids=LINKED))
    assert ledger.asks == [1, 2, 3, 1] and sorted(n for n, _m in ledger.paid) == list(LINKED)


def test_a_refusal_is_an_answer(tmp_path):
    ledger, inbox = Ledger(), []
    ledger.trouble = ["banned"]
    sweep(process(tmp_path, ledger, inbox, ids=LINKED))
    assert ledger.asks == [1, 2, 3] and inbox and 1 not in [n for n, _t in inbox]


def test_a_member_list_that_cannot_be_loaded_is_said_and_tried_again(tmp_path):
    ledger = Ledger()
    rig = sweep(sweep(process(tmp_path, ledger, [], chunk_fails=True)))
    assert rig.guild.chunks == 2 and any("could not be loaded" in line for line in rig.logs)


def within(seconds, coro):
    async def go():
        await asyncio.wait_for(coro, seconds)
    H.run(go())


def test_a_member_list_that_never_comes_does_not_hold_the_sweep(tmp_path):
    """Red on the old code: the sweep waited for good, and none followed it."""
    rig = process(tmp_path, Ledger(), [], chunk_fails="hangs")
    assert 5 <= rig.ns["_MEMBER_LIST_WAIT_S"] <= 300
    rig.ns["_MEMBER_LIST_WAIT_S"] = 0.01
    within(5, rig.ns["grant_booster_gold"]())
    assert any("could not be loaded" in line for line in rig.logs)


def test_a_member_list_that_never_comes_does_not_hold_the_rank_roles():
    """The same call in the 30 minute sync: the servers behind it are done."""
    ranked, member = [], SimpleNamespace(id=1, name="ann", global_name="Ann", bot=False)

    async def api(call):
        assert call.path == "/internal/linked-players"
        return H.Reply(200, json={"players": [{"discord_id": "1", "rating": 1500, "discord_username": "ann",
                                               "discord_display_name": "Ann"}]})

    async def chunk():
        return None

    async def update_member_role(who, rating):
        ranked.append((who.id, rating))
    servers = [Guild((), [], chunk_fails="hangs"), SimpleNamespace(chunk=chunk, members=[member])]
    rig = H.BotRig(api, funcs={"api_get", "sync_roles_periodic"}, assigns={"_MEMBER_LIST_WAIT_S"},
                   extra={"bot": SimpleNamespace(guilds=servers), "update_member_role": update_member_role})
    rig.ns["_MEMBER_LIST_WAIT_S"] = 0.01
    within(5, rig.ns["sync_roles_periodic"]())
    assert ranked == [(1, 1500)]


def test_the_ledger_row_is_unique():
    sql = [p for p in H.migration_files() if p.name.startswith("102_")]
    text = re.sub(r"\s+", " ", sql[0].read_text(encoding="utf-8"))
    table = text[text.index("booster_grants"):]
    assert re.search(r"uq_booster_grant_month UNIQUE ?\(discord_id, month\)", table, re.I)
