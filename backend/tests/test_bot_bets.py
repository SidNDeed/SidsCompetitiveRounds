"""A bet from Discord: asked for once, and the answer says what the server has.

Four paths place one (1v1, 2v2, FFA, a lobby), lifted from the bot with every
helper they call and run over a fake server that keeps one bet a player and
board, as the unique rows of bets, team_bets, ffa_bets and lobby_bets do."""

import ast
import copy
from types import SimpleNamespace

import pytest

import discord_collection_harness as H

ME = "S1"
BOARD = "0123456789abcdef"
FUNCS = {"api_post", "_api_read", "_bet_ack", "_bet_reply", "_bet_place", "_bet_answered", "_bet_on_record",
         "_bet_recorded_text", "_discord_bet_error", "_api_refusal_text", "_parse_bet_amount",
         "_place_discord_bet", "_place_discord_team_bet"}
ASSIGNS = {"_LOBBY_BET_MODE_LABEL", "API_REFUSAL_SHOWN_MAX", "BET_UNKNOWN"}
UNKNOWN = "Your bet may have gone through. Look at your bets in the game before you try again."
LISTED = ("1v1", "2v2", "ffa")     # the boards the player's bet list names


def modal_submit(name, source=None):
    """A modal class's on_submit, as a function that takes the modal."""
    for node in ast.parse(source or H.bot_source()).body:
        if isinstance(node, ast.ClassDef) and node.name == name:
            for item in node.body:
                if isinstance(item, ast.AsyncFunctionDef) and item.name == "on_submit":
                    return ast.Module(body=[copy.deepcopy(item)], type_ignores=[])
    raise AssertionError(name)


class Interaction:
    def __init__(self, ack="taken"):
        self.user, self.sent, self.done = SimpleNamespace(id=1), [], ack == "earlier"
        me = self

        class Response:
            async def defer(self, **kw):
                if ack == "refused":
                    raise RuntimeError("404 Unknown interaction")
                assert not me.done, "acknowledged twice"
                me.done = True

            def is_done(self):
                return me.done

            async def send_message(self, msg, ephemeral=False):
                assert ephemeral
                me.done = True
                me.sent.append(msg)

        class Followup:
            async def send(self, msg, ephemeral=False):
                assert ephemeral
                me.sent.append(msg)
        self.response, self.followup = Response(), Followup()


class Server:
    """One bet a player and board. `script` says, per ask, what the bot gets
    to see: "answer", "lost" (the server did its work, the answer was lost),
    "dead" (nothing was done, no answer) or a Reply of its own."""

    def __init__(self, *script, record=True):
        self.script, self.asks, self.bets, self.record = list(script), [], {}, record

    async def __call__(self, call):
        if call.path.startswith("/players/by-discord/"):
            if not self.record:
                raise OSError("down")
            return H.Reply(200, json={"steam_id": ME})
        if call.path.startswith(f"/players/{ME}/bets"):
            return H.Reply(200, json={"bets": list(self.bets.values())})
        p = call.params
        self.asks.append((call.path, p))
        assert call.total == 8.0
        step = self.script.pop(0) if self.script else "answer"
        if isinstance(step, H.Reply):
            return step
        if step == "dead":
            raise OSError("down")
        board = p.get("series_id") or p.get("team_series_id") or p["lobby_id"]
        key = (board, p.get("game_number"))
        if key in self.bets:
            reply = H.Reply(409, json={"detail": "Already bet on this series"})
        else:
            self.bets[key] = {
                "id": "b1", "amount": p["amount"], "series_id": board, "odds_multiplier": 1.5,
                "bet_on_name": "Team 1" if "team_series_id" in p else "Ann", "series_status": "active",
                "series_score": f"game {p['game_number']}" if "game_number" in p else "0-0", "state": "open"}
            reply = H.Reply(200, json={"status": "ok"})
        if step == "lost":
            reply.delay = 9.0
        return reply


MODES = ("1v1", "2v2", "ffa", "lobby")


def rig(server):
    return H.BotRig(server, funcs=FUNCS, assigns=ASSIGNS, extra={
        "discord": SimpleNamespace(Interaction=object), "TeamLiveBetView": object})


def place(r, mode, interaction, amount=100, game=3):
    ns, value = r.ns, SimpleNamespace(value=str(amount))
    if mode == "1v1":
        H.run(ns["_place_discord_bet"](interaction, BOARD, "S2", "Ann", amount, "Bob"))
    elif mode == "2v2":
        H.run(ns["_place_discord_team_bet"](
            interaction, SimpleNamespace(series_id=BOARD, t1_label="Ann+Cy", t2_label="Bob+Di"), 1, amount))
    else:
        name = "FfaBetModal" if mode == "ffa" else "LobbyBetModal"
        exec(compile(modal_submit(name), "<modal>", "exec"), ns)
        H.run(ns["on_submit"](SimpleNamespace(
            lobby_id=BOARD, game_number=game, bet_on_steam="S2", name="Ann", mode="team", target_steams="S2",
            target_label="Ann", amount_input=value), interaction))


@pytest.mark.parametrize("mode", MODES)
def test_a_bet_that_is_answered_is_asked_once(mode):
    server, i = Server(), Interaction()
    r = rig(server)
    place(r, mode, i)
    assert len(server.asks) == 1 and len(server.bets) == 1
    assert len(i.sent) == 1 and i.sent[0].startswith("✅ Bet placed: **100g**")


@pytest.mark.parametrize("mode", MODES)
def test_no_bet_when_discord_did_not_take_the_acknowledgement(mode):
    """Red on the old code: the bet was placed while the player was shown
    "interaction failed"."""
    server, i = Server(), Interaction("refused")
    r = rig(server)
    place(r, mode, i)
    assert server.asks == [] and server.bets == {} and i.sent == []
    assert sum("no bet was sent" in line for line in r.logs) == 1


@pytest.mark.parametrize("mode", MODES)
def test_an_acknowledgement_given_earlier_counts(mode):
    server, i = Server(), Interaction("earlier")
    place(rig(server), mode, i)
    assert len(server.bets) == 1 and i.sent[0].startswith("✅ Bet placed")


@pytest.mark.parametrize("mode", MODES)
def test_a_refusal_is_the_servers_own_sentence_and_is_not_asked_again(mode):
    server, i = Server(H.Reply(409, json={"detail": "Betting is closed"})), Interaction()
    place(rig(server), mode, i)
    assert len(server.asks) == 1 and i.sent == ["❌ Betting is closed"]


# -- an answer that was lost -------------------------------------------------------

@pytest.mark.parametrize("mode", LISTED)
def test_a_lost_answer_shows_the_bet_the_server_has(mode):
    """The bet was placed, its answer was lost. Red on the old code: "Bet
    failed: backend unreachable"."""
    server, i = Server("lost"), Interaction()
    place(rig(server), mode, i)
    assert len(server.asks) == 1 and len(server.bets) == 1
    [text] = i.sent
    assert text.startswith("✅ The server has your bet on record: **100g** on **%s**"
                           % ("Team 1" if mode == "2v2" else "Ann"))


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("first", ["dead", "lost", H.Reply(500, json={"detail": "boom"}),
                                   H.Reply(503, json={"detail": "starting"})], ids=["dead", "lost", "500", "503"])
@pytest.mark.parametrize("record", [True, False], ids=["record", "no record"])
def test_a_press_sends_one_request_whatever_became_of_its_answer(mode, first, record):
    """A second request would stake again for one press where the first bet does
    not stand in its way: the player linked another account meanwhile, or took
    the lobby bet back in the game. MUTATION: the request sent once more."""
    server, i = Server(first, record=record), Interaction()
    place(rig(server), mode, i)
    assert len(server.asks) == 1, server.asks
    if first == "lost" and record and mode in LISTED:
        assert len(i.sent) == 1 and i.sent[0].startswith("✅ The server has your bet on record: **100g**")
    else:
        assert i.sent == [UNKNOWN]


@pytest.mark.parametrize("change", ["another account", "taken back"])
def test_a_change_between_press_and_answer_costs_no_second_stake(change):
    """The bet is placed and its answer lost. Before the bot reads or asks
    anything more, the player links another account, which has no bet on the
    board, or takes the lobby bet back: its row no longer refuses a new one."""
    server, i, staked = Server("lost"), Interaction(), []
    place_one = server.__call__

    async def then_changed(call):
        before = len(server.bets)
        reply = await place_one(call)
        if len(server.bets) > before:
            staked.append(call.params["amount"])
            server.bets.clear()
        return reply
    place(rig(then_changed), "1v1" if change == "another account" else "lobby", i)
    assert staked == [100] and i.sent == [UNKNOWN]


def test_the_record_of_another_game_of_the_lobby_is_not_this_bet():
    server, i = Server("dead"), Interaction()
    server.bets[(BOARD, 2)] = {"id": "b0", "amount": 7, "series_id": BOARD, "bet_on_name": "Cy",
                               "series_score": "game 2"}
    place(rig(server), "ffa", i, game=3)
    assert len(server.bets) == 1 and i.sent == [UNKNOWN]


# -- the game an FFA bet is for ----------------------------------------------------

@pytest.mark.parametrize("game", [None, 0, ""])
def test_an_ffa_board_without_a_game_number_sends_nothing(game):
    """Red on the old code: the request went out without the number, and the
    api, which requires it, refused it with a list of field errors."""
    server, i = Server(), Interaction()
    place(rig(server), "ffa", i, game=game)
    assert server.asks == [] and len(i.sent) == 1 and i.sent[0].startswith("❌ No bet was sent")


def test_an_ffa_bet_names_its_game():
    server, i = Server(), Interaction()
    place(rig(server), "ffa", i, game=4)
    assert server.asks[0][1]["game_number"] == 4 and "(game 4)" in i.sent[0]
