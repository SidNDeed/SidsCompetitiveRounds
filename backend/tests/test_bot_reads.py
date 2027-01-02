"""A command that reads for a person tells "not there" from "no answer".

api_get gives None for a 404, a 500 and a timeout alike, and /rank, /stats,
/mystats, /cards, /compare, /graph and /game read None as "not there": while the
api restarted, a linked player was told to link again. _api_read gives the state
beside the answer, and every read a command cannot do without is asked that way.

Red on the old code: every row of test_a_read_without_an_answer_says_so."""

import asyncio
import typing
from types import SimpleNamespace

import pytest

import discord_collection_harness as H

SENTENCE = "❌ The server did not answer. Try again in a minute."
FUNCS = {"_api_read", "_fetch_rating_history", "cmd_rank", "cmd_stats", "cmd_mystats", "cmd_cards",
         "cmd_compare", "cmd_graph", "cmd_game"}
FAILURES = {
    "500": H.Reply(500, json={"detail": "boom"}),
    "503": H.Reply(503, json={"detail": "starting"}),
    "slower than 8 s": H.Reply(200, json={}, delay=9.0),
    "no connection": OSError("connection refused"),
}
NOT_THERE = H.Reply(404, json={"detail": "not found"})


def good(path):
    if path.startswith("/players/by-discord/"):
        n = path.rsplit("/", 1)[1]
        return {"steam_id": "S" + n, "display_name": "P" + n}
    if "/matches?" in path or path.startswith("/cards?"):
        return []
    if "/rating-history?" in path:
        return {"history": []}
    if path.startswith("/players/S"):
        return {"steam_id": path.split("/")[2].split("?")[0], "display_name": "P", "rating": 1500.0}
    raise AssertionError(path)


def rig(broken, reply):
    """The commands over an api that answers everything, but `broken`."""
    async def handler(call):
        if call.path.split("?")[0] == broken:
            if isinstance(reply, Exception):
                raise reply
            return reply
        return H.Reply(200, json=good(call.path))
    return H.BotRig(handler, funcs=FUNCS | {"_maybe_defer"}, assigns={"API_NO_ANSWER"}, extra={
        "Literal": typing.Literal, "_GraphMetric": str, "_GraphAxis": str, "_MPL_AVAILABLE": True,
        "RATING_HISTORY_FETCH": 10, "_history_to_points": lambda h: list(h or [])})


def member(n):
    return SimpleNamespace(id=n, display_name="M%d" % n)


# command -> (its arguments, the reads it cannot do without)
READS = {
    "cmd_rank": ((), ["/players/by-discord/1", "/players/S1"]),
    "cmd_stats": ((), ["/players/by-discord/1", "/players/S1"]),
    "cmd_mystats": ((), ["/players/by-discord/1", "/players/S1"]),
    "cmd_cards": ((member(2),), ["/players/by-discord/2", "/cards"]),
    "cmd_compare": ((member(2), member(3)), ["/players/by-discord/2", "/players/by-discord/3", "/players/S3",
                                             "/players/S2/matches"]),
    "cmd_graph": ((member(2), member(3)), ["/players/by-discord/3", "/players/S2"]),
    "cmd_graph bars": ((member(2), member(3), "winrate"), ["/players/by-discord/2", "/players/S3"]),
    "cmd_game": (("0123456789ab",), ["/matches/by-code/0123456789ab"]),
}
ROWS = [(cmd, path) for cmd, (_args, paths) in READS.items() for path in paths]


def ask(r, cmd):
    ctx = r.ctx(1, slash=True)
    H.run(r.ns[cmd.split()[0]](ctx, *READS[cmd][0]))
    return r.texts()


@pytest.mark.parametrize("failure", sorted(FAILURES))
@pytest.mark.parametrize("cmd,path", ROWS)
def test_a_read_without_an_answer_says_so(cmd, path, failure):
    r = rig(path, FAILURES[failure])
    assert ask(r, cmd) == [SENTENCE]
    assert any(c.path.split("?")[0] == path for c in r.calls)     # the broken read was really asked
    assert all(c.total == 8.0 for c in r.calls)                   # and every read has its bound


@pytest.mark.parametrize("cmd,path,says", [
    ("cmd_rank", "/players/by-discord/1", "Not linked"), ("cmd_stats", "/players/by-discord/1", "Not linked"),
    ("cmd_mystats", "/players/by-discord/1", "Not linked"), ("cmd_cards", "/players/by-discord/2", "not linked"),
    ("cmd_compare", "/players/by-discord/3", "not linked"), ("cmd_graph", "/players/by-discord/3", "Not linked: M3"),
    ("cmd_game", "/matches/by-code/0123456789ab", "No game found"),
])
def test_not_there_keeps_its_own_sentence(cmd, path, says):
    [text] = ask(rig(path, NOT_THERE), cmd)
    assert says in text and "did not answer" not in text


def test_an_empty_answer_is_an_answer():
    assert ask(rig("", None), "cmd_cards") == ["❌ No card data for that selection."]
    assert "haven't played each other yet" in ask(rig("", None), "cmd_compare")[0]


def test_the_read_itself():
    def read(reply):
        return H.run(rig("/players/S1", reply).ns["_api_read"]("/players/S1"))
    assert read(H.Reply(200, json={"a": 1})) == ("found", {"a": 1})
    assert read(NOT_THERE) == ("not found", None)
    assert [read(FAILURES[k]) for k in sorted(FAILURES)] == [("no answer", None)] * len(FAILURES)
    assert read(asyncio.TimeoutError()) == ("no answer", None)
