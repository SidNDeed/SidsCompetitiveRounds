"""The live bet posts across a stop of the bot: one post per game, and buttons
that answer again after a restart.

The bot's own four pollers (1v1, 2v2, FFA, open lobbies) over a fake Discord
that keeps its messages between two processes. discord.py 2.7.1 answers a press
only on a message this process sent or edited with a view (abc.py and
message.py both hand the view to store_view with the message's id); World.live
is that table, empty at each start.

"Red on the old code" below: the code that kept the message ids in process
memory, so every restart sent a second post for each live game and left the
first one with buttons that answer nobody."""

from types import SimpleNamespace

import pytest

import bot_restart_rig as B
import discord_collection_harness as H

BETS = 7201
FUNCS = {
    "api_get", "poll_live_bets", "_poll_live_bets_once", "poll_team_live_bets", "_poll_team_live_bets_once",
    "poll_ffa_live_bets", "_poll_ffa_live_bets_once", "poll_lobby_bets", "_poll_lobby_bets_once",
    "_fetch_bettable_lobbies", "_normalize_bettable_lobby", "_build_lobby_bet_targets", "_pair_label",
    "_format_live_bet_embed", "_format_team_live_bet_embed", "_format_ffa_live_bet_embed",
    "_format_lobby_bet_embed", "_bet_board_sig", "_bet_post_closed",
}
ASSIGNS = {
    "live_bet_messages", "team_live_bet_messages", "ffa_live_bet_messages", "lobby_bet_messages",
    "live_bet_last_sig", "team_live_bet_last_sig", "ffa_live_bet_last_sig", "live_bet_skip_counts",
    "team_live_bet_skip_counts", "ffa_live_bet_skip_counts", "_BET_BOARD_VERIFY_EVERY",
    "_LOBBY_BET_MODE_LABEL", "_lobby_bettable_backoff", "_lobby_bettable_seen_ok",
}
LOOP = {"1v1": "poll_live_bets", "2v2": "poll_team_live_bets", "ffa": "poll_ffa_live_bets",
        "lobby": "poll_lobby_bets"}
PATH = {"1v1": "/series/active", "2v2": "/team/series/active", "ffa": "/ffa/bettable", "lobby": "/ffa/lobbies"}
MODES = sorted(LOOP)
OPEN_WORDS = ("🟢", "buttons below")


def game(mode, gid="game-one", **kw):
    if mode == "1v1":
        row = {"series_id": gid, "p1_steam_id": "1", "p2_steam_id": "2", "p1_name": "Ann", "p2_name": "Bob",
               "p1_odds": 1.8, "p2_odds": 2.1, "bets_locked": False}
    elif mode == "2v2":
        row = {"series_id": gid, "t1a_name": "Ann", "t1b_name": "Bob", "t2a_name": "Cat", "t2b_name": "Dan",
               "t1_odds": 1.8, "t2_odds": 2.1, "bets_locked": False}
    elif mode == "ffa":
        row = {"lobby_id": gid, "game_number": 1, "bets_open": True,
               "players": [{"steam_id": str(i), "display_name": n, "odds_multiplier": 3.0, "rating": 1500}
                           for i, n in enumerate(("Ann", "Bob", "Cat"), 1)]}
    else:
        row = {"lobby_id": gid, "host_name": "Ann", "max_players": 10,
               "members": [{"steam_id": str(i), "name": n} for i, n in enumerate(("Ann", "Bob", "Cat"), 1)]}
    return {**row, **kw}


class Channel(B.Channel):
    """Messages that can be fetched, edited and deleted. `fail` holds what the
    next sends do instead, `fail_edit` the next edits."""

    def __init__(self, world):
        super().__init__(BETS)
        self.world, self.posts, self.fail_edit, self.edits = world, {}, [], 0

    async def send(self, content=None, *, embed=None, view=None, **kw):
        await super().send(content, embed=embed)
        msg = SimpleNamespace(id=9000 + len(self.sent), embeds=[embed], view=view)

        async def edit(**change):
            if self.fail_edit:
                raise self.fail_edit.pop(0)
            self.edits += 1
            if "embed" in change:
                msg.embeds = [change["embed"]]
            if "view" in change:
                msg.view = change["view"]
                self.world.live[msg.id] = msg.view
        msg.edit = edit
        self.posts[msg.id] = msg
        self.world.live[msg.id] = view
        return msg

    async def fetch_message(self, mid):
        if mid not in self.posts:
            raise B.NotFound(mid)
        return self.posts[mid]


class World:
    def __init__(self, folder):
        self.folder, self.live = folder, {}
        self.rows, self.down = {m: [] for m in MODES}, False
        self.channel = Channel(self)
        self.bot = B.Bot([B.Guild(1, [self.channel])])

    async def api(self, call):
        if self.down:
            return H.Reply(503, json={"detail": "down"})
        for mode, path in PATH.items():
            if call.path == path:
                return H.Reply(200, json={"series" if mode in ("1v1", "2v2") else "lobbies": self.rows[mode]})
        assert call.path == "/team/lobbies", call.path
        return H.Reply(200, json={"lobbies": []})

    def process(self, memory=None):
        self.live = {}
        memory = memory or B.Memory(self.folder)

        def view(kind):
            return lambda *a, **kw: SimpleNamespace(kind=kind)
        return B.bot_process(self.bot, self.api, memory, funcs=FUNCS, assigns=ASSIGNS, extra={
            "LIVE_BETS_CHANNEL_ID": BETS, "KeptIds": B.bot_memory.KeptIds, "LiveBetView": view("1v1"),
            "TeamLiveBetView": view("2v2"), "FfaLiveBetView": view("ffa"), "LobbyBetView": view("lobby")})

    def answers(self):
        """The ids of the posts whose buttons answer in this process."""
        return sorted(mid for mid, view in self.live.items() if view is not None)

    def shows_buttons(self):
        return sorted(mid for mid, msg in self.channel.posts.items() if msg.view is not None)


@pytest.mark.parametrize("mode", MODES)
def test_a_restart_keeps_the_post_and_its_buttons_answer_again(tmp_path, mode):
    """Red on the old code."""
    w = World(tmp_path)
    w.rows[mode] = [game(mode)]
    B.tick(w.process(), LOOP[mode])
    (mid,) = w.channel.posts
    assert w.answers() == [mid]
    rig = w.process()
    assert w.shows_buttons() == [mid] and w.answers() == []     # shown, and nobody at home
    B.tick(rig, LOOP[mode])
    assert list(w.channel.posts) == [mid] and w.answers() == [mid]


@pytest.mark.parametrize("point, posts", [("before the send", 1), ("after the send, before the mark", 2),
                                          ("after the mark", 1)])
@pytest.mark.parametrize("mode", MODES)
def test_a_stop_at_each_point_posts_once_or_twice_never_not_at_all(tmp_path, mode, point, posts):
    """Twice, when the process ended before it could note the id: the first post
    stays without an owner, the second one answers."""
    w = World(tmp_path)
    w.rows[mode] = [game(mode)]
    memory = B.Memory(tmp_path)
    if point == "before the send":
        w.channel.fail = [B.Killed(point)]
    elif point == "after the mark":
        memory.kill_after = "game-one"
    else:
        memory.kill_before = "game-one"
    assert B.tick(w.process(memory), LOOP[mode]) is True, "the process was not stopped at the point"
    rig = w.process()
    for _ in range(2):
        B.tick(rig, LOOP[mode])
    assert len(w.channel.posts) == posts and w.answers() == [max(w.channel.posts)]


@pytest.mark.parametrize("mode", MODES)
def test_a_game_that_ended_while_the_bot_was_down_has_its_post_closed(tmp_path, mode):
    """Red on the old code: the post kept its buttons and its open bets for
    good. Closed once: the next process does not touch it."""
    w = World(tmp_path)
    w.rows[mode] = [game(mode)]
    B.tick(w.process(), LOOP[mode])
    ((mid, msg),) = w.channel.posts.items()
    if mode != "1v1":
        assert any(word in msg.embeds[0].description for word in OPEN_WORDS)
    w.rows[mode] = []
    B.tick(w.process(), LOOP[mode])
    shown = msg.embeds[0]
    assert msg.view is None and "betting closed" in f"{shown.title} {shown.description}".lower()
    assert not any(word in shown.description for word in OPEN_WORDS)
    edits = w.channel.edits
    B.tick(w.process(), LOOP[mode])
    assert w.channel.edits == edits and list(w.channel.posts) == [mid]


def test_a_closed_post_keeps_what_it_said_about_the_game(tmp_path):
    w = World(tmp_path)
    w.rows["1v1"] = [game("1v1", p1_wins=1)]
    rig = w.process()
    B.tick(rig, LOOP["1v1"])
    w.rows["1v1"] = []
    B.tick(rig, LOOP["1v1"])
    (msg,) = w.channel.posts.values()
    assert "Ann" in msg.embeds[0].title
    assert msg.embeds[0].description.split("\n") == [
        "Series: **1 - 0**", "Odds: **1.8x** Ann / **2.1x** Bob", "", "🔒 Betting closed"]


@pytest.mark.parametrize("mode", MODES)
def test_a_close_that_failed_is_still_due_after_a_restart(tmp_path, mode):
    w = World(tmp_path)
    w.rows[mode] = [game(mode)]
    B.tick(w.process(), LOOP[mode])
    w.rows[mode], w.channel.fail_edit = [], [RuntimeError("500")]
    B.tick(w.process(), LOOP[mode])
    assert len(w.shows_buttons()) == 1
    B.tick(w.process(), LOOP[mode])
    assert w.shows_buttons() == []


@pytest.mark.parametrize("mode", MODES)
def test_a_feed_that_does_not_answer_closes_nothing(tmp_path, mode):
    w = World(tmp_path)
    w.rows[mode] = [game(mode)]
    B.tick(w.process(), LOOP[mode])
    w.down = True
    rig = w.process()
    B.tick(rig, LOOP[mode])
    assert len(w.shows_buttons()) == 1
    w.down = False
    for _ in range(2):
        B.tick(rig, LOOP[mode])
    assert len(w.channel.posts) == 1 and len(w.answers()) == 1


@pytest.mark.parametrize("mode", MODES)
def test_a_post_deleted_by_hand_while_the_bot_was_down_is_replaced_once(tmp_path, mode):
    w = World(tmp_path)
    w.rows[mode] = [game(mode)]
    B.tick(w.process(), LOOP[mode])
    w.channel.posts.clear()
    for _ in range(2):
        B.tick(w.process(), LOOP[mode])
    assert len(w.channel.posts) == 1 and w.answers() == list(w.channel.posts)


@pytest.mark.parametrize("mode", MODES)
def test_a_post_whose_answer_was_lost_stands_once_and_is_edited(tmp_path, mode):
    """Red before the post carried a nonce: a second one beside it. Discord
    answers the second try with the first post, whose buttons are those of the
    view of the first try, so the next poll edits it."""
    w = World(tmp_path)
    w.rows[mode] = [game(mode)]
    once = B.Once(w.channel, lose=1)
    rig = w.process()
    for _ in range(2):
        B.tick(rig, LOOP[mode])
    assert len(w.channel.posts) == 1 and w.channel.edits == 0
    B.tick(rig, LOOP[mode])
    assert len(w.channel.posts) == 1 and w.channel.edits == 1
    assert len(once.nonces) == 2 and len(set(once.nonces)) == 1


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("mode", MODES)
def test_a_post_deleted_right_after_it_was_made_is_made_anew(tmp_path, mode, restart):
    """With the nonce of the deleted post Discord would answer with that one."""
    w = World(tmp_path)
    w.rows[mode] = [game(mode)]
    B.Once(w.channel)
    rig = w.process()
    B.tick(rig, LOOP[mode])
    w.channel.posts.clear()
    rig = w.process() if restart else rig
    for _ in range(2):
        B.tick(rig, LOOP[mode])
    assert len(w.channel.posts) == 1 and set(w.channel.posts) <= set(w.answers())


def test_the_next_game_of_an_ffa_lobby_has_its_own_post_after_a_restart(tmp_path):
    w = World(tmp_path)
    w.rows["ffa"] = [game("ffa")]
    B.tick(w.process(), LOOP["ffa"])
    w.rows["ffa"] = [game("ffa", game_number=2)]
    for _ in range(2):
        B.tick(w.process(), LOOP["ffa"])
    first, second = w.channel.posts
    assert w.shows_buttons() == [second] and w.answers() == [second]


def test_a_folder_that_is_not_durable_leaves_the_posts_as_before(tmp_path):
    """The control for the first test: without the memory, a second post."""
    w = World(tmp_path)
    w.rows["1v1"] = [game("1v1")]
    for _ in range(2):
        B.tick(w.process(B.Memory(tmp_path, mounted=False)), LOOP["1v1"])
    assert len(w.channel.posts) == 2
