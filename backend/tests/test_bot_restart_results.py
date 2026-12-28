"""The results of 1v1, 2v2 and FFA in Discord, across a stop of the bot.

A finished game is posted once, or in the worst case twice (a stop between the
send and its mark), and never not at all while the bot is away for less than
60 minutes. Each row runs the bot's own loops over a fake Discord and a fake
api that answers as the routes do (their time filter, their page size, newest
first), stops the process at a named point and starts another one over the
same memory folder.

"Red on the old code" below: the code that kept its marks in process memory,
marked before the send and looked back 2 minutes."""

import urllib.parse

import pytest

import bot_restart_rig as B
import discord_collection_harness as H

RESULTS, GAMBLERS = 7001, 7002
FUNCS = {
    "api_get", "poll_recent_series", "poll_team_recent_series", "poll_ffa_recent_matches",
    "before_poll", "before_team_series_poll", "before_ffa_matches_poll",
    "_post_results", "_result_time", "_ffa_recent_rows",
    "log_series_result", "log_team_series_result", "log_ffa_match_result", "post_bet_outcomes",
    "update_series_roles", "_series_tournament_tag", "_rules_summary", "_ffa_settings_summary",
    "_ffa_score_parts", "get_rank_name", "rank_emoji", "streak_str",
}
ASSIGNS = {"RESULT_LOOKBACK_MIN", "RESULT_SENDS_PER_TICK", "_RESULT_REFUSED", "_FFA_PAGE", "_FFA_PAGES", "_FFA_HALVES_PER_POINT", "RANK_ROLES",
           "seen_series", "seen_team_series", "seen_ffa_matches"}
BEFORE = ("before_poll", "before_team_series_poll", "before_ffa_matches_poll")
LOOP = {"1v1": "poll_recent_series", "2v2": "poll_team_recent_series", "ffa": "poll_ffa_recent_matches"}
MODES = sorted(LOOP)


def result(mode, n, minutes, bets=0):
    """The feed row of result number n, ended `minutes` ago."""
    rid, end = f"{n:08d}-0000-4000-8000-000000000000", B.ago(minutes).isoformat()
    code = f"CODE{n:08d}"
    if mode == "1v1":
        return {"series_id": rid, "completed_at": end, "game_codes": [code], "rules": None,
                "p1_name": "Ann", "p1_steam_id": "1", "p1_discord_id": str(100 + n), "p1_rating": 1510.0,
                "p1_rating_change": 8.0, "p1_streak": 1, "p1_series_wins": 2,
                "p2_name": "Bob", "p2_steam_id": "2", "p2_discord_id": None, "p2_rating": 1490.0,
                "p2_rating_change": -8.0, "p2_streak": -1, "p2_series_wins": 0,
                "winner_name": "Ann", "winner_steam_id": "1",
                "bets": [{"bettor_name": f"Cat {i}", "amount": 100, "payout": 200, "won": True,
                          "bet_on_name": "Ann", "odds_multiplier": 2.0} for i in range(bets)]}
    if mode == "2v2":
        def seat(name):
            return {"name": name, "rating": 1500.0, "rating_change": 5.0}
        return {"series_id": rid, "completed_at": end, "game_codes": [code], "rules": None, "winner_team": 1,
                "t1_series_wins": 2, "t2_series_wins": 1, "t1a": seat("Ann"), "t1b": seat("Bob"),
                "t2a": seat("Cat"), "t2b": seat("Dan")}
    return {"match_id": rid, "ended_at": end, "player_count": 3, "duration_seconds": 600, "settings": None,
            "players": [{"display_name": n_, "placement": i + 1, "rating_change": 1.0, "rounds_won": 1,
                         "points_total": 2, "kills": 3} for i, n_ in enumerate(("Ann", "Bob", "Cat"))]}


class Api:
    """The three feeds, with the routes' own bounds. `down` holds the paths
    that answer 503, `refused` the calls that were answered so."""

    def __init__(self):
        self.rows = {m: [] for m in MODES}
        self.down, self.asked, self.refused = set(), [], []

    def _since(self, mode, key, minutes):
        rows = [r for r in self.rows[mode] if B.datetime.fromisoformat(r[key]) >= B.ago(minutes)]
        return sorted(rows, key=lambda r: r[key], reverse=True)

    async def __call__(self, call):
        parts = urllib.parse.urlsplit(call.path)
        q = {k: int(v) for k, v in urllib.parse.parse_qsl(parts.query)}
        self.asked.append((parts.path, q))
        if parts.path in self.down or call.path in self.down:
            self.refused.append(call.path)
            return H.Reply(503, json={"detail": "down"})
        if parts.path == "/series/recent":
            assert 1 <= q["minutes"] <= 43200 and 1 <= q.get("limit", 20) <= 200
            return H.Reply(200, json={"series": self._since("1v1", "completed_at", q["minutes"])[:q.get("limit", 20)]})
        if parts.path == "/team/series/recent":
            assert 1 <= q["minutes"] <= 60
            return H.Reply(200, json={"series": self._since("2v2", "completed_at", q["minutes"])})
        if parts.path == "/ffa/recent":
            size = q.get("page_size", 5)
            assert 1 <= size <= 30
            rows = sorted(self.rows["ffa"], key=lambda r: r["ended_at"], reverse=True)
            return H.Reply(200, json={"matches": rows[q["page"] * size:(q["page"] + 1) * size]})
        raise AssertionError(call.path)


class World:
    """One server with a results channel, the gambler channel, and an api."""

    def __init__(self, folder, guilds=None):
        self.folder, self.api = folder, Api()
        self.results, self.gamblers = B.Channel(RESULTS), B.Channel(GAMBLERS)
        self.guilds = guilds or [B.Guild(1, [self.results])]
        self.bot = B.Bot(self.guilds, [self.gamblers])
        self.roles = []         # (server, member) of each rank role update, in order

    def process(self, memory=None, role_kill=None):
        """A new process of the bot, its memory read from the folder."""
        memory = memory or B.Memory(self.folder)

        async def find_member(guild, did):
            return B.SimpleNamespace(id=int(did), guild=guild)

        async def update_member_role(member, rating):
            self.roles.append((member.guild.id, member.id))
            if role_kill:
                raise B.Killed("in the role step")
        return B.bot_process(self.bot, self.api, memory, funcs=FUNCS, assigns=ASSIGNS, before=BEFORE, extra={
            "SERIES_LOG_CHANNEL_ID": RESULTS, "LIVE_BETS_CHANNEL_ID": GAMBLERS,
            "find_member": find_member, "update_member_role": update_member_role})

    def started(self):
        """The folder after a first start with nothing finished yet."""
        rig = self.process()
        for mode in MODES:
            assert B.tick(rig, LOOP[mode]) is False
        assert self.results.sent == [] and self.gamblers.sent == []
        return self

    def codes(self, channel=None):
        """Which results the channel shows, by the /game code in the footer."""
        return [int(s.embed.footer.rsplit("/game ", 1)[1][4:] if "CODE" in s.embed.footer
                    else s.embed.footer.rsplit("/game ", 1)[1][:8])
                for s in (channel or self.results).sent]


# -- nothing lost while the bot is away ----------------------------------------

@pytest.mark.parametrize("minutes", [3, 55])
@pytest.mark.parametrize("mode", MODES)
def test_a_result_finished_while_the_bot_was_down_is_posted_once_when_it_is_back(tmp_path, mode, minutes):
    """Red on the old code: its start marked the last minutes as seen, and its
    loops looked back 2."""
    w = World(tmp_path).started()
    w.api.rows[mode] = [result(mode, 1, minutes)]
    rig = w.process()
    for _ in range(3):
        B.tick(rig, LOOP[mode])
    assert w.codes() == [1]
    again = w.process()
    B.tick(again, LOOP[mode])
    assert w.codes() == [1]


@pytest.mark.parametrize("mode", MODES)
def test_after_a_long_stop_the_oldest_result_goes_first_ten_at_a_time(tmp_path, mode):
    """25 missed results: 10, 10 and 5, in the order they were played."""
    w = World(tmp_path).started()
    w.api.rows[mode] = [result(mode, n, 57 - 2 * n) for n in range(1, 26)]
    rig = w.process()
    seen = []
    for _ in range(4):
        B.tick(rig, LOOP[mode])
        seen.append(len(w.results.sent))
    assert seen == [10, 20, 25, 25]
    assert w.codes() == list(range(1, 26))


def test_the_feeds_are_asked_for_the_last_60_minutes(tmp_path):
    w = World(tmp_path).started()
    assert ("/series/recent", {"minutes": 60, "limit": 200}) in w.api.asked
    assert ("/team/series/recent", {"minutes": 60}) in w.api.asked


# -- a stop at each point ------------------------------------------------------

@pytest.mark.parametrize("point, posts", [("before the send", 1), ("after the send, before the mark", 2),
                                          ("after the mark", 1)])
@pytest.mark.parametrize("mode", MODES)
def test_a_stop_at_each_point_posts_once_or_twice_never_not_at_all(tmp_path, mode, point, posts):
    w = World(tmp_path).started()
    w.api.rows[mode] = [result(mode, 1, 5)]
    memory = B.Memory(tmp_path)
    if point == "before the send":
        w.results.fail = [B.Killed(point)]
    elif point == "after the mark":
        memory.kill_after = ":post:"
    else:
        memory.kill_before = ":post:"
    assert B.tick(w.process(memory), LOOP[mode]) is True, "the process was not stopped at the point"
    rig = w.process()
    for _ in range(2):
        B.tick(rig, LOOP[mode])
    assert w.codes() == [1] * posts


# -- a failed send ---------------------------------------------------------------

@pytest.mark.parametrize("mode", MODES)
def test_a_send_that_discord_refuses_is_tried_again_on_the_next_tick(tmp_path, mode):
    """Red on the old code for 1v1 and 2v2, which marked before the send."""
    w = World(tmp_path).started()
    rig = w.process()
    w.api.rows[mode] = [result(mode, 1, 1)]
    w.results.fail = [RuntimeError("500"), RuntimeError("500")]
    B.tick(rig, LOOP[mode])
    B.tick(rig, LOOP[mode])
    assert w.results.sent == [] and len([ln for ln in rig.logs if "tried again next tick" in ln]) == 2
    B.tick(rig, LOOP[mode])
    B.tick(rig, LOOP[mode])
    assert w.codes() == [1]


@pytest.mark.parametrize("status", [400, 403, 404])
@pytest.mark.parametrize("mode", MODES)
def test_a_result_that_discord_refuses_for_good_is_not_sent_again(tmp_path, mode, status):
    """Without the final word the second tick sends it again."""
    w = World(tmp_path).started()
    w.api.rows[mode] = [result(mode, 1, 1)]
    w.results.fail = [H._HTTPException(status)]
    rig = w.process()
    B.tick(rig, LOOP[mode])
    B.tick(rig, LOOP[mode])
    B.tick(w.process(), LOOP[mode])
    assert w.results.sent == [] and w.results.fail == []


@pytest.mark.parametrize("status", [400, 403, 404])
def test_a_bets_channel_that_refuses_does_not_hold_back_the_newest_results(tmp_path, status):
    """Twelve results with bets: tried again at every tick, ten refused bet
    posts use up the ten sends, and results 11 and 12 never go out."""
    w = World(tmp_path).started()
    w.api.rows["1v1"] = [result("1v1", n, 30 - n, bets=1) for n in range(1, 13)]
    w.gamblers.fail = [H._HTTPException(status) for _ in range(99)]
    rig = w.process()
    for _ in range(5):
        B.tick(rig, "poll_recent_series")
    assert w.codes() == list(range(1, 13)) and w.gamblers.sent == []
    assert len(w.gamblers.fail) == 99 - 12


def test_each_server_has_its_own_mark(tmp_path):
    """The second server's send fails: only that one is tried again."""
    one, two = B.Channel(RESULTS), B.Channel(RESULTS)
    w = World(tmp_path, guilds=[B.Guild(1, [one]), B.Guild(2, [two])]).started()
    rig = w.process()
    w.api.rows["1v1"] = [result("1v1", 1, 1)]
    two.fail = [RuntimeError("500")]
    B.tick(rig, "poll_recent_series")
    assert (w.codes(one), w.codes(two)) == ([1], [])
    B.tick(rig, "poll_recent_series")
    assert (w.codes(one), w.codes(two)) == ([1], [1])


@pytest.mark.parametrize("mode", MODES)
def test_a_result_whose_answer_was_lost_stands_once_in_each_server(tmp_path, mode):
    """Red before the posts carried a nonce: the first server had it twice. The
    rule goes by author, so with one nonce for both the second had none."""
    one, two = B.Channel(RESULTS), B.Channel(RESULTS)
    w = World(tmp_path, guilds=[B.Guild(1, [one]), B.Guild(2, [two])]).started()
    posts = 3 if mode == "1v1" else 2                   # the bets on a 1v1 have a post of their own
    once = B.Once(one, two, w.gamblers, lose=posts)
    w.api.rows[mode] = [result(mode, 1, 1, bets=1)]
    for _ in range(3):
        B.tick(w.process(), LOOP[mode])
    assert (w.codes(one), w.codes(two), len(w.gamblers.sent)) == ([1], [1], posts - 2)
    assert len(once.nonces) == 2 * posts and len(set(once.nonces)) == posts


def test_a_server_whose_results_channel_is_not_there_yet_gets_the_result_once_it_is(tmp_path):
    w = World(tmp_path, guilds=[B.Guild(1)]).started()
    rig = w.process()
    w.api.rows["1v1"] = [result("1v1", 1, 1)]
    B.tick(rig, "poll_recent_series")
    w.guilds[0].channels[RESULTS] = w.results
    B.tick(rig, "poll_recent_series")
    B.tick(rig, "poll_recent_series")
    assert w.codes() == [1]


# -- the bet outcomes and the rank roles ---------------------------------------------

def test_a_failed_bet_post_does_not_repeat_the_result_and_is_not_lost(tmp_path):
    w = World(tmp_path).started()
    rig = w.process()
    w.api.rows["1v1"] = [result("1v1", 1, 1, bets=2)]
    w.gamblers.fail = [RuntimeError("500")]
    for _ in range(3):
        B.tick(rig, "poll_recent_series")
    assert w.codes() == [1]
    assert [s.embed.title for s in w.gamblers.sent] == ["💰 Bets settled: Ann wins 2-0 vs Bob"]


def test_a_failed_result_does_not_repeat_the_bet_post(tmp_path):
    w = World(tmp_path).started()
    rig = w.process()
    w.api.rows["1v1"] = [result("1v1", 1, 1, bets=1)]
    w.results.fail = [RuntimeError("500")]
    for _ in range(3):
        B.tick(rig, "poll_recent_series")
    assert w.codes() == [1] and len(w.gamblers.sent) == 1


def test_a_series_nobody_bet_on_posts_no_bet_outcome(tmp_path):
    w = World(tmp_path).started()
    rig = w.process()
    w.api.rows["1v1"] = [result("1v1", 1, 1)]
    for _ in range(2):
        B.tick(rig, "poll_recent_series")
    assert w.codes() == [1] and w.gamblers.sent == []


def test_a_stop_between_the_result_and_its_rank_roles_leaves_the_roles_to_the_next_start(tmp_path):
    w = World(tmp_path).started()
    w.api.rows["1v1"] = [result("1v1", 1, 1)]
    memory = B.Memory(tmp_path)
    memory.kill_after = ":post:"
    assert B.tick(w.process(memory), "poll_recent_series") is True
    assert w.roles == []
    rig = w.process()
    for _ in range(3):
        B.tick(rig, "poll_recent_series")
    assert w.roles == [(1, 101)] and w.codes() == [1]


def test_a_stop_in_the_role_step_runs_it_again_without_a_second_post(tmp_path):
    w = World(tmp_path).started()
    w.api.rows["1v1"] = [result("1v1", 1, 1)]
    assert B.tick(w.process(role_kill=True), "poll_recent_series") is True
    B.tick(w.process(), "poll_recent_series")
    assert w.roles == [(1, 101), (1, 101)] and w.codes() == [1]


# -- the first start, and a feed that did not answer --------------------------------------

@pytest.mark.parametrize("mode", MODES)
def test_a_first_start_posts_nothing_old_and_everything_new(tmp_path, mode):
    w = World(tmp_path)
    w.api.rows[mode] = [result(mode, n, 10 * n) for n in range(1, 5)]
    rig = w.process()
    B.tick(rig, LOOP[mode])
    B.tick(rig, LOOP[mode])
    assert w.results.sent == []
    w.api.rows[mode].append(result(mode, 9, 0))
    B.tick(rig, LOOP[mode])
    B.tick(w.process(), LOOP[mode])
    assert w.codes() == [9]


@pytest.mark.parametrize("mode", MODES)
def test_a_feed_that_does_not_answer_at_the_first_start_is_not_an_empty_feed(tmp_path, mode):
    """Read as empty, the first start would mark nothing and the next tick
    would post an hour of old results."""
    w = World(tmp_path)
    w.api.rows[mode] = [result(mode, n, 10 * n) for n in range(1, 5)]
    w.api.down = {"/series/recent", "/team/series/recent", "/ffa/recent"}
    rig = w.process()
    B.tick(rig, LOOP[mode])
    assert w.api.refused, "the feed answered at the first start"
    w.api.down = set()
    B.tick(rig, LOOP[mode])
    B.tick(rig, LOOP[mode])
    assert w.results.sent == []


def test_a_folder_that_is_not_durable_leaves_the_bot_posting_as_before(tmp_path):
    w = World(tmp_path)
    memory = B.Memory(tmp_path, mounted=False)
    assert [ln for ln in memory.logs if "NOT DURABLE" in ln]
    rig = w.process(memory)
    B.tick(rig, "poll_recent_series")
    w.api.rows["1v1"] = [result("1v1", 1, 1)]
    for _ in range(3):
        B.tick(rig, "poll_recent_series")
    assert w.codes() == [1]
    after = w.process(B.Memory(tmp_path, mounted=False))      # a rebuild: a first start
    B.tick(after, "poll_recent_series")
    B.tick(after, "poll_recent_series")
    assert w.codes() == [1]


# -- many results in one process ----------------------------------------------------------

@pytest.mark.parametrize("mode", ["1v1", "2v2"])
def test_the_five_hundredth_result_is_not_posted_twice(tmp_path, mode):
    """Red on the old code: at 501 marks it emptied the set, the newest one
    with it, and the next tick posted the whole look back again."""
    w = World(tmp_path)
    rig = w.process(B.Memory(tmp_path, mounted=False))        # memory only: 1,500 file writes prove nothing here
    B.tick(rig, LOOP[mode])
    for batch in range(52):
        w.api.rows[mode] = (w.api.rows[mode] + [result(mode, 10 * batch + i, 0) for i in range(10)])[-20:]
        B.tick(rig, LOOP[mode])
    assert sorted(w.codes()) == list(range(520))


# -- the FFA feed has no time filter -----------------------------------------------------------

def test_more_ffas_than_one_page_are_all_found_and_older_ones_left_alone(tmp_path):
    w = World(tmp_path).started()
    w.api.rows["ffa"] = [result("ffa", n, 5 * n) for n in range(1, 9)] + [result("ffa", n, 61 + n) for n in range(9, 30)]
    rig = w.process()
    w.api.asked.clear()
    B.tick(rig, "poll_ffa_recent_matches")
    assert w.codes() == [8, 7, 6, 5, 4, 3, 2, 1]
    assert [q["page"] for _p, q in w.api.asked] == [0, 1]      # it stops at the first row past the hour


def test_an_ffa_page_that_does_not_answer_ends_the_tick_not_the_first_start(tmp_path):
    """Seven FFAs in the hour and the second page is down: a first start that
    marked the first page alone would post the other two as new."""
    w = World(tmp_path)
    w.api.rows["ffa"] = [result("ffa", n, 5 * n) for n in range(1, 8)]
    w.api.down = {"/ffa/recent?page=1&page_size=5"}
    rig = w.process()
    B.tick(rig, "poll_ffa_recent_matches")
    assert w.api.refused, "the second page answered at the first start"
    w.api.down = set()
    B.tick(rig, "poll_ffa_recent_matches")
    B.tick(rig, "poll_ffa_recent_matches")
    assert w.results.sent == []
