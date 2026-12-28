"""The Gambler signup message and the role behind it.

One message stands in the channel: it is found again by its kept id, however
far up it is; a check that failed is made again; a history that could not be
read is no reason to post a second one. The role a reaction and /gambler give
is the role the ping mentions (_ping_role_resolve)."""

import asyncio
import sys
from types import SimpleNamespace

import pytest

import bot_restart_rig as B
import discord_collection_harness as H

if str(H.BACKEND) not in sys.path:
    sys.path.append(str(H.BACKEND))

import bot_memory  # noqa: E402

ROLE_FUNCS = {"_gambler_roles", "_ping_role_resolve", "_ping_role_matches", "_ping_role_norm",
              "on_raw_reaction_add", "on_raw_reaction_remove", "cmd_gambler"}


class NotFound(Exception):
    pass


class Channel:
    """The signup channel. `messages`, newest first; `fails` names the calls
    that raise."""

    def __init__(self):
        self.messages, self.fails, self.posts, self.looked = [], set(), 0, 0

    def message(self, mid):
        async def add_reaction(emoji):
            if "reaction" in self.fails:
                raise RuntimeError("403")
        footer = SimpleNamespace(text="scr-gambler-signup-v1")
        return SimpleNamespace(id=mid, author=SimpleNamespace(id=5), embeds=[SimpleNamespace(footer=footer)],
                               add_reaction=add_reaction)

    async def fetch_message(self, mid):
        if "fetch" in self.fails:
            raise RuntimeError("500")
        for m in self.messages:
            if m.id == mid:
                return m
        raise NotFound()

    async def history(self, limit):
        self.looked += 1
        if "history" in self.fails:
            raise RuntimeError("500")
        for m in self.messages[:limit]:
            yield m

    async def send(self, embed, *, nonce):
        if "send" in self.fails:
            raise RuntimeError("500")
        self.posts += 1
        m = self.message(1000 + self.posts)
        self.messages.insert(0, m)
        return m


def process(folder, ch):
    """One process of the bot; its poll reads no series."""
    async def api(call):
        return H.Reply(503, json={})
    embed = SimpleNamespace(set_footer=lambda text: None)
    return H.BotRig(
        api, funcs={"api_get", "poll_gambler_pings", "_ensure_gambler_signup_message"},
        assigns={"_gambler_pinged", "_gambler_seeded", "_gambler_signup_checked", "_gambler_signup_due",
                 "_gambler_msg_id", "_GAMBLER_PINGS", "_GAMBLER_SIGNUP", "GAMBLER_EMOJI", "GAMBLER_SIGNUP_MARKER"},
        extra={"bot": SimpleNamespace(get_channel=lambda cid: ch, user=SimpleNamespace(id=5)),
               "GAMBLER_SIGNUP_CHANNEL_ID": 77, "LIVE_BETS_CHANNEL_ID": 77, "GAMBLER_ROLE_NAME": "Gambler",
               "_memory": bot_memory.BotMemory(folder, log=lambda line: None, ismount=lambda p: True),
               "discord": SimpleNamespace(NotFound=NotFound, Embed=lambda **kw: embed)})


def ticks(rig, n=1):
    for _ in range(n):
        H.run(rig.ns["poll_gambler_pings"]())
        rig.clock.advance(10)
    return rig


def test_the_message_is_found_by_its_id_however_far_up_it_is(tmp_path):
    """Red on the old code: below the 50 newest messages it was posted again."""
    ch = Channel()
    assert ticks(process(tmp_path, ch)).ns["_gambler_msg_id"] == 1001 and ch.posts == 1
    ch.messages = [SimpleNamespace(id=n, author=SimpleNamespace(id=9), embeds=[]) for n in range(60)] + ch.messages
    assert ticks(process(tmp_path, ch)).ns["_gambler_msg_id"] == 1001
    assert ch.posts == 1


def test_a_message_deleted_right_after_it_was_posted_is_posted_anew(tmp_path):
    """With the nonce of the deleted one Discord would answer with that one."""
    ch = Channel()
    once = B.Once(ch)
    ticks(process(tmp_path, ch))
    ch.messages.clear()
    assert ticks(process(tmp_path, ch)).ns["_gambler_msg_id"] == 1002
    assert len(ch.messages) == 1 and len(set(once.nonces)) == 2


def test_a_message_posted_before_the_store_was_there_is_found_in_the_history(tmp_path):
    ch = Channel()
    ch.messages = [ch.message(300)]
    assert ticks(process(tmp_path, ch)).ns["_gambler_msg_id"] == 300
    looked = ch.looked
    assert ticks(process(tmp_path, ch)).ns["_gambler_msg_id"] == 300
    assert ch.posts == 0 and ch.looked == looked           # the second start knows the id


@pytest.mark.parametrize("fails", ["history", "send"])
def test_a_check_that_failed_is_made_again_until_it_worked(tmp_path, fails):
    """Red on the old code: "history" posted at once, "send" was never tried
    again."""
    ch = Channel()
    ch.fails = {fails}
    rig = ticks(process(tmp_path, ch), 12)
    assert ch.posts == 0 and rig.ns["_gambler_msg_id"] is None and ch.looked == 2   # once a minute
    ch.fails = set()
    ticks(rig, 12)
    assert ch.posts == 1 and rig.ns["_gambler_msg_id"] == 1001


def test_a_kept_message_that_cannot_be_read_is_not_posted_again(tmp_path):
    ch = Channel()
    ticks(process(tmp_path, ch))
    ch.fails = {"fetch"}
    rig = ticks(process(tmp_path, ch), 3)
    assert ch.posts == 1 and rig.ns["_gambler_msg_id"] is None
    ch.fails = set()
    assert ticks(rig, 6).ns["_gambler_msg_id"] == 1001


def test_a_deleted_message_is_posted_again_once(tmp_path):
    ch = Channel()
    ticks(process(tmp_path, ch))
    ch.messages = []
    rig = ticks(process(tmp_path, ch), 12)
    assert ch.posts == 2 and rig.ns["_gambler_msg_id"] == 1002


def test_a_reaction_the_bot_could_not_add_does_not_lose_the_message(tmp_path):
    """Red on the old code: the id was kept only after the reaction."""
    ch = Channel()
    ch.fails = {"reaction"}
    assert ticks(process(tmp_path, ch), 12).ns["_gambler_msg_id"] == 1001 and ch.posts == 1


# -- the role -----------------------------------------------------------------

class Member:
    def __init__(self):
        self.id, self.roles = 3, []

    async def add_roles(self, *roles, reason):
        self.roles.extend(roles)

    async def remove_roles(self, *roles, reason):
        self.roles = [r for r in self.roles if r not in roles]


def server(*names):
    """(the rig, its member, its roles): roles named so, the oldest first."""
    roles = [SimpleNamespace(id=i + 1, name=n) for i, n in enumerate(names)]
    member = Member()
    guild = SimpleNamespace(roles=list(reversed(roles)), get_member=lambda uid: member)

    async def api(call):
        raise AssertionError("no request")
    rig = H.BotRig(api, funcs=ROLE_FUNCS, assigns={"PING_ROLES_MAX", "GAMBLER_EMOJI"}, extra={
        "bot": SimpleNamespace(get_guild=lambda gid: guild, user=SimpleNamespace(id=5)), "_gambler_msg_id": 1,
        "GAMBLER_ROLE_NAME": "Gambler", "unicodedata": __import__("unicodedata"),
        "_maybe_defer": lambda ctx, private=False: asyncio.sleep(0),
        "discord": SimpleNamespace(Member=Member, Forbidden=NotFound, utils=SimpleNamespace(
            get=lambda seq, name: next((r for r in seq if r.name == name), None)))})
    rig.guild = guild
    return rig, member, roles


def react(rig, member, kind):
    H.run(rig.ns[f"on_raw_reaction_{kind}"](
        SimpleNamespace(message_id=1, emoji="🎲", user_id=3, guild_id=8, member=member)))


def toggle(rig, member):
    said = []

    async def send(text, **kw):
        said.append(text)
    H.run(rig.ns["cmd_gambler"](SimpleNamespace(guild=rig.guild, author=member, send=send)))
    return said[0]


def test_a_role_with_another_case_is_given_as_it_is_pinged():
    """Red on the old code: the ping mentioned "gambler", and a reaction did
    nothing."""
    rig, member, roles = server("gambler")
    react(rig, member, "add")
    assert member.roles == [roles[0]]
    react(rig, member, "remove")
    assert member.roles == []
    assert "You now have" in toggle(rig, member) and member.roles == [roles[0]]
    assert "Removed" in toggle(rig, member) and member.roles == []


def test_with_two_roles_of_the_name_the_oldest_is_given_and_both_are_taken():
    """The ping mentions both, so one of them left behind goes on pinging."""
    rig, member, roles = server("Gambler", "Gambler")
    react(rig, member, "add")
    assert member.roles == [roles[0]]
    member.roles = list(roles)
    assert "Removed" in toggle(rig, member) and member.roles == []


def test_a_role_nobody_can_name_for_sure_is_not_given():
    rig, member, _roles = server("GAMBLER", "gambler")
    react(rig, member, "add")
    assert member.roles == [] and "doesn't exist" in toggle(rig, member)
