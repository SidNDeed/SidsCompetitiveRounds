"""Tournaments in Discord across a stop of the bot: each step is told once (in
the worst case twice), and one win never shows as "(x2)".

The bot's own loops over a fake Discord whose members keep their roles between
two processes, and a fake api that answers the bot's watch route. A process is
stopped at a named point and another one starts over the same memory folder.

"Red on the old code" below: the code that kept the last status and "completion
told" in process memory, so a start within 24 hours after a tournament of 16
or more gave its roles a second time, which reads as a second win."""

import time
from datetime import timedelta

import pytest

import bot_restart_rig as B
import discord_collection_harness as H

ANNOUNCE, BOARD = 7101, 7102
WINNER, SECOND, THIRD = "SCR Tournament Winner", "SCR Tournament Runner Up", "SCR Tournament 3rd Place"
PART, PART2 = "SCR Tournament Participant", "SCR Tournament Participant 2"
X2 = " (x2)"
ALL_ROLES = (WINNER, SECOND, THIRD, WINNER + X2, SECOND + X2, THIRD + X2, PART, PART2)
FUNCS = {
    "api_get", "poll_tournaments", "nag_pending_async_matches", "_publish_tournament_board",
    "_told", "_dm_due", "_dm_done", "_settle_trophy", "_settle_tournament_roles",
    "_promote_role", "_grant_trophy", "_grant_participant",
    "_resolve_trophy_role", "_dm_user", "_announce_in_channel", "_fmt_pt", "_fmt_pt_rel", "_unix_ts",
    "_tsync_tally", "_tsync_tally_for", "_tsync_times", "_tsync_progress", "_tsync_rule",
    "_tsync_signups_open_text",
}
ASSIGNS = {
    "ASYNC_DEADLINE_DAYS", "_TSYNC_VOTE_HOW", "_watch_cache", "_match_nag_at", "_tournament_board_ids", "_tb_swept",
    "_TOURNAMENTS", "_TOURNAMENT_NAGS", "_STEP_TRIES", "_dm_tries", "_trophy_tries", "_trophy_next", "_STEPS_BEHIND",
    "_tournament_state", "_notified_completed", "_notified_prestart", "_notified_match_scheduled",
    "_notified_nag_date", "TROPHY_X2_SUFFIX",
}
OPEN_SYNC, OPEN_ASYNC = "**Tournament signups open.**", "**Async tournament signups open.**"
LOCKED, STARTED = "**Async tournament locked.**", "**Async tournament started.**"
SYNC_LOCKED, SYNC_STARTED = "**Tournament locked.**", "**Tournament started.**"
COMPLETE = "**Tournament complete.**"


def tournament(status, n=16, tid="t1", kind="async", first=1, **kw):
    """A watch row: n confirmed entrants, Discord ids 100 + first and up; the
    podium is the first three."""
    t = {"tournament_id": tid, "status": status, "kind": kind, "min_players": 8,
         "default_start_ts": B.ago(-600).isoformat(), "scheduled_start_ts": None, "lock_at": B.ago(-300).isoformat(),
         "signups": [{"signup_id": f"{tid}-s{i}", "steam_id": str(i), "display_name": f"Entrant {i}",
                      "discord_id": str(100 + i), "is_speculative": False, "mod_version": "1.0"}
                     for i in range(first, first + n)],
         "matches": [], "prize_gold": [1000, 500, 250], "prize_xp": [5000, 2500, 1250], "prize_players": n,
         "winner_signup_id": None, "runner_up_signup_id": None, "third_place_signup_id": None}
    if status == "completed":
        t.update(winner_signup_id=f"{tid}-s{first}", runner_up_signup_id=f"{tid}-s{first + 1}",
                 third_place_signup_id=f"{tid}-s{first + 2}")
    t.update(kw)
    return t


class World:
    def __init__(self, folder, **roles):
        """`roles`: m101=[...], the roles a member holds before anything."""
        self.folder, self.watch, self.down = folder, [], False
        self.channel, self.board = B.Channel(ANNOUNCE), B.Channel(BOARD)
        self.members = {i: B.Member(i, *roles.get(f"m{i}", ())) for i in range(101, 141)}
        self.bot = B.Bot([B.Guild(1, roles=ALL_ROLES, members=self.members.values())], [self.channel, self.board])
        self.boards = []

    async def api(self, call):
        if self.down:
            return H.Reply(503, json={"detail": "down"})
        if call.path == "/tournaments/internal/watch":
            return H.Reply(200, json={"tournaments": self.watch, "latest_mod_version": "1.0"})
        if call.path.startswith("/tournaments/current?"):
            return H.Reply(503, json={"detail": "no tally in this rig"})
        raise AssertionError(call.path)

    def process(self, memory=None):
        def build(t, kind, tally=None):
            return (kind, t and t["tournament_id"])

        async def find_member(guild, did):
            return self.members.get(int(did))
        memory = memory or B.Memory(self.folder)
        return B.bot_process(self.bot, self.api, memory, funcs=FUNCS, assigns=ASSIGNS, extra={
            "TOURNAMENT_CHANNEL_ID": ANNOUNCE, "SCR_TOURNAMENTS_CHANNEL": BOARD, "find_member": find_member,
            "TROPHY_ROLE_1": WINNER, "TROPHY_ROLE_2": SECOND, "TROPHY_ROLE_3": THIRD,
            "TROPHY_ROLE_PART": PART, "TROPHY_ROLE_PART2": PART2, "_build_tournament_board_embed": build})

    def poll(self, *watch, memory=None, rig=None):
        """One tick of the loop over this watch answer; (rig, stopped)."""
        rig = rig or self.process(memory)
        self.watch = list(watch)
        return rig, B.tick(rig, "poll_tournaments")

    def began(self, *watch):
        """The folder after a first start over this watch answer; what that
        start said is not counted (test_a_first_start_tells_nothing_...)."""
        self.poll(*watch)
        self.channel.sent.clear()
        self.bot.dms.clear()
        return self

    def away(self, seconds):
        """Set the last good poll of this memory that far back."""
        B.Memory(self.folder).put("tournaments", "polled", int(time.time()) - seconds)
        return self

    def told(self, head):
        return [s.content for s in self.channel.sent if s.content.startswith(head)]

    def holds(self, i):
        return self.members[100 + i].names()


# -- one win is one win -------------------------------------------------------------

def test_a_start_after_a_completed_tournament_gives_no_role_a_second_time(tmp_path):
    """Red on the old code: the winner showed as "(x2)" and every entrant as a
    second-time participant after one tournament."""
    w = World(tmp_path).began(tournament("running"))
    w.poll(tournament("completed"))
    first = {i: w.holds(i) for i in range(1, 17)}
    assert first[1] == sorted([WINNER, PART]) and first[2] == sorted([SECOND, PART])
    assert first[3] == sorted([THIRD, PART]) and first[4] == [PART]
    for _ in range(2):
        w.poll(tournament("completed"))         # a rebuild each
    assert {i: w.holds(i) for i in range(1, 17)} == first
    assert len(w.told(COMPLETE)) == 1


@pytest.mark.parametrize("point", ["before the role", "after the role, before its mark", "after its mark"])
def test_a_stop_in_the_role_step_gives_the_role_once(tmp_path, point):
    """The winner's own step, stopped at each point: afterwards the plain
    role, never "(x2)", never nothing."""
    w = World(tmp_path).began(tournament("running"))
    memory, winner = B.Memory(tmp_path), w.members[101]
    if point == "before the role":
        winner.fail = [B.Killed(point)]
    elif point == "after its mark":
        memory.kill_after = (":1st:", "done")
    else:
        memory.kill_before = (":1st:", "done")
    _, stopped = w.poll(tournament("completed"), memory=memory)
    assert stopped, "the process was not stopped at the point"
    for _ in range(2):
        w.poll(tournament("completed"))
    assert w.holds(1) == sorted([WINNER, PART])
    assert [w.holds(i) for i in range(4, 17)] == [[PART]] * 13
    assert len(w.told(COMPLETE)) == 1


def test_a_second_win_in_another_tournament_is_x2_and_stays_one_step(tmp_path):
    """The control: a real second win still counts, once, and takes the plain
    role's place."""
    w = World(tmp_path, m101=[WINNER, PART]).began(tournament("running"))
    w.poll(tournament("completed"))
    w.poll(tournament("completed"))
    assert w.holds(1) == sorted([WINNER + X2, PART2])


def test_a_stop_between_the_new_role_and_the_old_one_leaves_x2_alone(tmp_path):
    w = World(tmp_path, m101=[WINNER]).began(tournament("running"))
    w.members[101].after = [B.Killed("after the x2 role")]
    _, stopped = w.poll(tournament("completed"))
    assert stopped and w.holds(1) == sorted([WINNER, WINNER + X2])
    w.poll(tournament("completed"))
    assert w.holds(1) == sorted([WINNER + X2, PART])


def test_a_tournament_over_before_the_memory_began_gives_plain_roles_only(tmp_path):
    """The first start after the deploy, or an old folder after a switch of
    machines: another process may have given the roles already."""
    w = World(tmp_path, m101=[WINNER, PART])
    rig, _ = w.poll(tournament("completed"))
    w.poll(tournament("completed"))
    assert w.holds(1) == sorted([WINNER, PART])         # not a second win
    assert w.holds(2) == sorted([SECOND, PART])         # not nothing either
    assert w.channel.sent == []
    assert [ln for ln in rig.logs if "was over before this memory saw it" in ln]


def test_no_role_is_touched_while_its_goal_cannot_be_written(tmp_path, monkeypatch):
    """A full disk: a role given now would be forgotten by a stop, and read as
    an earlier win by the next start."""
    w = World(tmp_path).began(tournament("running"))
    rig = w.process()

    def refuse(*a, **k):
        raise OSError(28, "No space left on device")
    with monkeypatch.context() as mp:
        mp.setattr(B.bot_memory.os, "replace", refuse)
        for _ in range(2):
            w.poll(tournament("completed"), rig=rig)
        assert [m.calls for m in w.members.values() if m.calls] == []
    w.poll(tournament("completed"), rig=rig)
    assert w.holds(1) == sorted([WINNER, PART])


def test_a_refused_role_is_tried_every_five_minutes_while_the_feed_has_the_tournament(tmp_path):
    """Two hours of a Discord that refuses, then the role. A tick inside the
    five minutes asks Discord nothing."""
    w = World(tmp_path).began(tournament("running"))
    winner = w.members[101]
    winner.fail = [RuntimeError("500")] * 48            # the podium role and the participant role, 24 times
    rig, _ = w.poll(tournament("completed"))
    for n in range(1, 24):
        assert len(winner.fail) == 48 - 2 * n
        w.poll(tournament("completed"), rig=rig)        # seconds later: too early
        assert len(winner.fail) == 48 - 2 * n
        rig.clock.advance(300)
        w.poll(tournament("completed"), rig=rig)
    assert winner.fail == [] and w.holds(1) == [] and w.holds(2) == sorted([SECOND, PART])
    rig.clock.advance(300)
    w.poll(tournament("completed"), rig=rig)
    assert w.holds(1) == sorted([WINNER, PART]) and len(w.told(COMPLETE)) == 1


@pytest.mark.parametrize("disk", ["writable", "full at the first start"])
def test_a_tournament_that_another_bot_finished_gives_no_second_role(tmp_path, monkeypatch, disk):
    """This memory saw the tournament running, another bot saw it end and gave
    the roles, then this one is back: the role held is that win, not an earlier
    one. With a full disk the time of the last poll stays the old one, so the
    next start comes to the same answer."""
    w = World(tmp_path).began(tournament("running")).away(3600)
    w.members[101].roles = [B.Role(WINNER), B.Role(PART)]
    if disk != "writable":
        def refuse(*a, **k):
            raise OSError(28, "No space left on device")
        memory = B.Memory(tmp_path)
        with monkeypatch.context() as mp:
            mp.setattr(B.bot_memory.os, "replace", refuse)
            w.poll(tournament("completed"), memory=memory)
        assert [m.calls for m in w.members.values() if m.calls] == []
    for _ in range(2):
        w.poll(tournament("completed"))
    assert w.holds(1) == sorted([WINNER, PART])         # one win
    assert w.holds(2) == sorted([SECOND, PART])         # a role still missing is given


@pytest.mark.parametrize("seconds, role", [(540, WINNER + X2), (660, WINNER)])
def test_ten_minutes_without_a_poll_is_the_line(tmp_path, seconds, role):
    """A rebuild of a few minutes keeps a true second win; after a longer stop
    nobody goes up a tier, and the log names the tournament."""
    w = World(tmp_path, m101=[WINNER]).began(tournament("running")).away(seconds)
    rig, _ = w.poll(tournament("completed"))
    assert role in w.holds(1)
    assert len([ln for ln in rig.logs if "may have ended under another bot" in ln]) == (role == WINNER)


def test_a_memory_without_a_last_poll_gives_plain_roles_only(tmp_path):
    """The first start of this rule over a memory that has begun already."""
    w = World(tmp_path, m101=[WINNER]).began(tournament("running"))
    B.Memory(tmp_path).drop("tournaments", "polled")
    w.poll(tournament("completed"))
    assert w.holds(1) == sorted([WINNER, PART])


def test_a_second_win_counts_a_first_one_whose_role_is_still_owed(tmp_path):
    w = World(tmp_path).began(tournament("running"), tournament("running", tid="t2"))
    w.members[101].fail = [RuntimeError("500")] * 2
    rig, _ = w.poll(tournament("completed"), tournament("running", tid="t2"))
    assert w.holds(1) == []
    for _ in range(2):
        w.poll(tournament("completed", tid="t2"), tournament("completed"), rig=rig)
        rig.clock.advance(300)
    assert w.holds(1) == sorted([WINNER + X2, PART2])


def test_under_16_players_no_roles_and_one_announcement(tmp_path):
    w = World(tmp_path).began(tournament("running", n=15))
    for _ in range(2):
        w.poll(tournament("completed", n=15))
    assert [m.calls for m in w.members.values() if m.calls] == []
    assert len(w.told(COMPLETE)) == 1


# -- the steps ---------------------------------------------------------------------------

def test_signups_open_is_told_once_however_often_the_bot_starts(tmp_path):
    """Red on the old code: each start told it again."""
    w = World(tmp_path).began()
    both = tournament("voting", kind="sync"), tournament("voting", tid="t2")
    for _ in range(3):
        w.poll(*both)
    assert len(w.told(OPEN_SYNC)) == 1 and len(w.told(OPEN_ASYNC)) == 1


@pytest.mark.parametrize("status, named", [("locked", True), ("running", False)])
def test_a_start_time_that_has_passed_is_not_named(tmp_path, status, named):
    """A timed tournament that locked, and perhaps started, while the bot was
    away."""
    w = World(tmp_path).began(tournament("voting", kind="sync"))
    w.poll(tournament(status, kind="sync", scheduled_start_ts=B.ago(-60 if named else 60).isoformat()))
    assert ("Start time" in w.told(SYNC_LOCKED)[0]) is named
    assert "players confirmed. " in w.told(SYNC_LOCKED)[0] and w.told(SYNC_LOCKED)[0].endswith("Bracket visible in-game.")
    assert ("Start time" in w.bot.dms_to(101)[0]) is named and ("at that time" in w.bot.dms_to(101)[0]) is named
    assert ("It has started" in w.bot.dms_to(101)[0]) is not named


def test_a_tournament_seen_running_right_after_voting_is_told_locked_and_started(tmp_path):
    """Red on the old code: an async tournament is locked for one server tick,
    and the message that explains how to play went out only in that tick."""
    w = World(tmp_path).began(tournament("voting"))
    rig, _ = w.poll(tournament("running"))
    w.poll(tournament("running"), rig=rig)
    w.poll(tournament("running"))
    assert [s.content.split(".**")[0] for s in w.channel.sent] == [
        "**Async tournament locked", "**Async tournament started"]
    for i in range(1, 17):
        assert len(w.bot.dms_to(100 + i)) == 1 and "play a normal private lobby together" in w.bot.dms_to(100 + i)[0]


def test_steps_that_happened_while_the_bot_was_down_are_told_when_it_is_back(tmp_path):
    """Red on the old code. The whole life of a sync tournament, one start of
    the bot per step."""
    w = World(tmp_path).began()
    for status in ("voting", "locked", "running", "completed"):
        w.poll(tournament(status, kind="sync"))
    assert [s.content.split(".**")[0] for s in w.channel.sent] == [
        "**Tournament signups open", "**Tournament locked", "**Tournament started", "**Tournament complete"]


def test_a_first_start_tells_nothing_that_is_behind(tmp_path):
    w = World(tmp_path)
    watch = [tournament("voting"), tournament("locked", tid="t2"), tournament("running", tid="t3"),
             tournament("completed", tid="t4", n=8)]
    for _ in range(2):
        w.poll(*watch)
    assert w.channel.sent == [] and w.bot.dms == []
    w.poll(tournament("running", tid="t2"))             # what comes next is told
    assert len(w.told(STARTED)) == 1 and w.told(LOCKED) == []


@pytest.mark.parametrize("status", ["locked", "running", "completed"])
@pytest.mark.parametrize("kind", ["sync", "async"])
def test_a_tournament_new_to_an_older_memory_is_told_from_here_on_only(tmp_path, kind, status):
    """The bot moved to a machine whose folder is older: the memory has begun
    and knows other tournaments, not this one. What is behind it was told by
    the other machine: no post, no message to its players. Its next step is
    told."""
    w = World(tmp_path).began(tournament("running", tid="t0", first=21))
    for _ in range(2):
        w.poll(tournament(status, kind=kind, n=8))
    assert w.channel.sent == [] and w.bot.dms == []
    after = {"locked": "running", "running": "completed"}.get(status)
    if after:
        for _ in range(2):
            w.poll(tournament(after, kind=kind, n=8))
        assert len(w.channel.sent) == 1 and w.bot.dms == []


def test_a_tournament_that_opened_while_the_bot_was_down_is_told_and_followed(tmp_path):
    """The control: a tournament in voting is new to everybody."""
    w = World(tmp_path).began(tournament("running", tid="t0", first=21))
    for _ in range(2):
        w.poll(tournament("voting"))
    w.poll(tournament("locked"))
    assert len(w.told(OPEN_ASYNC)) == 1 and len(w.told(LOCKED)) == 1
    assert [len(w.bot.dms_to(100 + i)) for i in range(1, 17)] == [1] * 16


@pytest.mark.parametrize("status, head", [("voting", OPEN_ASYNC), ("locked", LOCKED), ("completed", COMPLETE)])
def test_a_step_the_channel_refused_is_told_on_the_next_tick(tmp_path, status, head):
    w = World(tmp_path).began(*([] if status == "voting" else [tournament("voting")]))
    w.channel.fail = [RuntimeError("500")]
    rig, _ = w.poll(tournament(status, n=8))
    assert w.told(head) == []
    w.poll(tournament(status, n=8), rig=rig)
    w.poll(tournament(status, n=8), rig=rig)
    assert len(w.told(head)) == 1


@pytest.mark.parametrize("point, posts", [("before the send", 1), ("after the send, before the mark", 2),
                                          ("after the mark", 1)])
def test_a_stop_at_each_point_tells_a_step_once_or_twice_never_not_at_all(tmp_path, point, posts):
    w = World(tmp_path).began(tournament("voting"))
    memory = B.Memory(tmp_path)
    if point == "before the send":
        w.channel.fail = [B.Killed(point)]
    elif point == "after the mark":
        memory.kill_after = "t1:locked"
    else:
        memory.kill_before = "t1:locked"
    _, stopped = w.poll(tournament("locked"), memory=memory)
    assert stopped, "the process was not stopped at the point"
    w.poll(tournament("locked"))
    assert len(w.told(LOCKED)) == posts


def test_a_step_whose_answer_was_lost_is_told_once_and_to_everybody(tmp_path):
    """The channel's line and the first two messages stand, unknown to the bot.
    Red before they carried a nonce: each of the three stood twice."""
    w = World(tmp_path).began(tournament("voting"))
    once = B.Once(w.channel, bot=w.bot, lose=3)
    for _ in range(2):
        w.poll(tournament("locked"))
    assert len(w.told(LOCKED)) == 1
    assert sorted(uid for uid, _text in w.bot.dms) == list(range(101, 117))
    assert len(once.nonces) == 17 + 3 and len(set(once.nonces)) == 17


def test_a_stop_among_the_lock_messages_leaves_nobody_without_one(tmp_path):
    w = World(tmp_path).began(tournament("voting"))
    w.bot.dm_fail = {105: [B.Killed("the fifth message")]}
    _, stopped = w.poll(tournament("locked"))
    assert stopped and len(w.bot.dms) == 4
    w.poll(tournament("locked"))
    assert [len(w.bot.dms_to(100 + i)) for i in range(1, 17)] == [1] * 16
    assert len(w.told(LOCKED)) == 1


def test_a_message_that_failed_is_sent_again_and_closed_messages_are_left_alone(tmp_path):
    w = World(tmp_path).began(tournament("voting"))
    w.bot.dm_fail = {101: [RuntimeError("500")], 102: [B.Forbidden("closed")] * 50, 103: [RuntimeError("500")] * 50}
    rig, _ = w.poll(tournament("locked"))
    for _ in range(20):
        w.poll(tournament("locked"), rig=rig)
    assert len(w.bot.dms_to(101)) == 1 and len(w.bot.dms_to(104)) == 1
    assert len(w.bot.dm_fail[102]) == 49        # one attempt
    assert len(w.bot.dm_fail[103]) == 40        # ten, then no more in this process


def test_the_15_minute_reminder_and_next_up_are_not_repeated_by_a_start(tmp_path):
    """Red on the old code."""
    w = World(tmp_path).began(tournament("voting", kind="sync"))
    soon = tournament("locked", kind="sync", scheduled_start_ts=B.ago(-10).isoformat())
    for _ in range(2):
        w.poll(soon)
    assert len(w.told("**Tournament starts in")) == 1
    assert len([d for d in w.bot.dms_to(101) if "Your tournament starts in" in d]) == 1
    match = {"match_id": "m1", "status": "scheduled", "round": 2, "scheduled_ready_at": None,
             "p1_name": "Entrant 1", "p2_name": "Entrant 2", "p1_discord_id": "101", "p2_discord_id": "102"}
    for _ in range(2):
        w.poll(tournament("running", kind="sync", matches=[match]))
    for i in (1, 2):
        assert len([d for d in w.bot.dms_to(100 + i) if "Next up" in d]) == 1


def test_an_async_bracket_longer_than_the_store_keeps_an_entry_is_not_told_again(tmp_path):
    now = [1_800_000_000.0]

    def memory():
        return B.Memory(tmp_path, now=lambda: now[0])
    w = World(tmp_path)
    w.poll(tournament("voting"), memory=memory())
    rig, _ = w.poll(tournament("running"), memory=memory())
    for _day in range(60):
        now[0] += 86400
        w.poll(tournament("running"), rig=rig)
    assert len(w.told(LOCKED)) == 1 and len(w.told(STARTED)) == 1
    assert len(w.bot.dms_to(101)) == 1


def test_the_daily_reminder_is_not_repeated_by_a_start_on_the_same_day(tmp_path):
    """Red on the old code. (Two UTC days when the row runs across midnight:
    then each day has its own.)"""
    match = {"match_id": "m1", "status": "ready", "started_at": B.ago(5 * 1440).isoformat(),
             "deadline_at": B.ago(-1440).isoformat(), "p1_name": "Entrant 1", "p2_name": "Entrant 2",
             "p1_discord_id": "101", "p2_discord_id": "102"}
    t = tournament("running", matches=[match])
    w = World(tmp_path).began(t)
    day = B.ago(0).date()
    for _ in range(3):
        rig, _ = w.poll(t)
        B.tick(rig, "nag_pending_async_matches")
    days = 1 + (B.ago(0).date() - day) // timedelta(days=1)
    assert len(w.bot.dms_to(101)) == days and len(w.bot.dms_to(102)) == days


def test_a_stop_between_the_two_daily_reminders_sends_the_first_one_once(tmp_path):
    """One mark for both players. Red before the messages carried a nonce: the
    first player had the reminder twice."""
    match = {"match_id": "m1", "status": "ready", "started_at": B.ago(5 * 1440).isoformat(),
             "deadline_at": B.ago(-1440).isoformat(), "p1_name": "Entrant 1", "p2_name": "Entrant 2",
             "p1_discord_id": "101", "p2_discord_id": "102"}
    t = tournament("running", matches=[match])
    w = World(tmp_path).began(t)
    w.bot.dm_fail = {102: [B.Killed("the second player's message")]}
    once = B.Once(bot=w.bot)
    rig, _ = w.poll(t)
    assert B.tick(rig, "nag_pending_async_matches") is True
    rig, _ = w.poll(t)
    B.tick(rig, "nag_pending_async_matches")
    assert len(w.bot.dms_to(102)) == 1
    assert len(w.bot.dms_to(101)) == len(set(once.nonces)) // 2      # one a UTC day, two nonces a day


# -- the board -------------------------------------------------------------------------------

def board_rig(w):
    """A bot that has its board message and has read nothing yet."""
    class Message:
        id = 8001

        async def edit(self, *, embeds):
            w.boards.append(embeds)

    async def fetch_message(mid):
        return Message()
    w.board.fetch_message = fetch_message
    rig = w.process()
    rig.ns["_tournament_board_ids"][BOARD] = 8001
    rig.ns["_tb_swept"].add(BOARD)
    return rig


@pytest.mark.parametrize("broken", [{"signups": None}, {"signups": [{}]}, {"status": None}, {"tournament_id": None}])
def test_a_tournament_that_cannot_be_read_holds_back_no_other(tmp_path, broken):
    """Red on the old code: the tick ended at that row, every 30 s, for as
    long as the feed carried it."""
    w = World(tmp_path).began(tournament("voting", tid="bad"), tournament("voting"))
    w.poll({**tournament("locked", tid="bad"), **broken}, tournament("locked"))
    assert len(w.told(LOCKED)) == 1 and len(w.bot.dms) == 16


def test_the_board_stays_as_it_is_while_nothing_can_be_read(tmp_path):
    """Red on the old code: "No active tournament" while one was open."""
    w = World(tmp_path)
    w.down, w.watch = True, [tournament("running")]
    rig = board_rig(w)
    B.tick(rig, "poll_tournaments")
    B.tick(rig, "_publish_tournament_board")
    assert w.boards == [] and w.board.sent == []
    w.down = False
    B.tick(rig, "_publish_tournament_board")
    assert w.boards == [[("sync", None), ("async", "t1")]]


def test_the_board_says_so_when_there_is_no_tournament(tmp_path):
    """The control: a good answer with no tournament in it is an answer."""
    w = World(tmp_path)
    rig = board_rig(w)
    B.tick(rig, "poll_tournaments")
    B.tick(rig, "_publish_tournament_board")
    assert w.boards == [[("sync", None), ("async", None)]]
