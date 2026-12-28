"""The bot's side of a 2v2 or FFA flag, and the payload it is given. No
database: the statement itself runs in test_cheat_modes_sql_pg.py. Names and
ids are MADE UP."""

import asyncio
import datetime as dt
import os
import sys
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import flag_evidence  # noqa: E402
import test_bot_text_escape as bt  # noqa: E402

G, S, F = ("%s0000000-0000-0000-0000-000000000001" % c for c in "abc")
AT = dt.datetime(2026, 1, 5, 12, 0, tzinfo=dt.timezone.utc)
FOUR = [{"steam_id": "765611900000092%d" % (10 + i), "name": "Made_up *%s*" % n} for i, n in enumerate("ABCD")]


def _row(mode, **over):
    row = {"id": F, "mode": mode, "game_id": G, "series_id": S if mode == "2v2" else None,
           "discord_evidence_revision": 1, "flag_reason": "review",
           "flag_details": {"line": "synthetic line 7 of 9", "also_in_game": []}, "auto_invalidated": False,
           "player_steam_ids": [FOUR[2]["steam_id"]], "reviewed_at": None, "review_action": None,
           "created_at": AT, "is_ranked": True, "duration": 321, "invalidated_at": None,
           "invalidation_reason": None, "players": list(FOUR)}
    row.update(over)
    return row


@pytest.mark.parametrize("mode", ("2v2", "ffa"))
def test_the_payload_marks_one_player_and_names_no_1v1_match(mode):
    p = flag_evidence.mode_flag_payload(_row(mode))
    assert (p["mode"], p["match_id"], p["game_id"], p["game_code"]) == (mode, None, G, "A00000000000")
    assert [x["marked"] for x in p["players"]] == [False, False, True, False]
    assert not {"p1_steam_id", "p2_steam_id", "suspect_steam_ids"} & set(p)


class _Pending(dict):
    """The map of posted flags whose ack is still out (bot_memory.KeptIds)."""

    def nonce(self, key):
        return "nonce of %s" % (key,)


class _Feed:
    """The bot's http session: answers the feed, records what it was asked."""

    def __init__(self, flags):
        self.flags, self.asked = flags, []

    def get(self, url, **kw):
        self.asked.append(kw["params"])
        shown = self.flags if kw["params"].get("modes") == 1 else [f for f in self.flags if "mode" not in f]
        return bt._Resp(200, {"flags": shown})


def _poll(source, flags):
    sink, acked, feed = bt._Sink(), [], _Feed(flags)

    async def ack(flag_id, revision):
        acked.append((flag_id, revision))
        return True
    discord = bt._discord()
    ns = bt._lift_bot(source, ("poll_anticheat_flags", "_mode_flag_embed", "_flag_color_and_emoji", "_review_flag_line",
                               "_flag_embed_text", "_escape_text", "_escape_md"), bt.HELPER_PARTS,
                      {"http_session": feed, "API_SECRET_KEY": "x", "ADMIN_CHANNEL_ID": 1, "API_BASE_URL": "http://made.up",
                       "aiohttp": bt._AIOHTTP, "discord": discord, "datetime": dt.datetime,
                       "_flag_posts_pending_ack": _Pending(), "_ack_anticheat_flag": ack,
                       "bot": types.SimpleNamespace(get_channel=lambda _i: sink)})
    asyncio.run(ns["poll_anticheat_flags"]())
    return sink.sent, acked, feed.asked


@pytest.mark.parametrize("mode, word", (("2v2", "2v2"), ("ffa", "FFA")))
def test_the_bot_asks_for_the_modes_and_prints_the_marked_player_apart(mode, word):
    sent, acked, asked = _poll(bt.TEXT, [flag_evidence.mode_flag_payload(_row(mode))])
    assert asked == [{"limit": 50, "modes": 1}] and acked == [(F, 1)]
    (e,) = sent
    assert word in e.title and G in e.description and "advisory" in e.description and "321s" in e.description
    marked, rest = e.field("Marked player"), e.field("Also in the game")
    assert FOUR[2]["steam_id"] in marked and "Made\\_up \\*C\\*" in marked and marked.count("\n") == 0
    assert FOUR[2]["steam_id"] not in rest and rest.count("\n") == 2
    assert e.field("Detector evidence") == "synthetic line 7 of 9"


def test_a_bot_that_does_not_ask_is_sent_nothing_it_cannot_print():
    old = bt.TEXT.replace('params = {"limit": 50, "modes": 1}', 'params = {"limit": 50}')
    assert old != bt.TEXT
    sent, acked, asked = _poll(old, [flag_evidence.mode_flag_payload(_row("ffa"))])
    assert (sent, acked, asked) == ([], [], [{"limit": 50}])
