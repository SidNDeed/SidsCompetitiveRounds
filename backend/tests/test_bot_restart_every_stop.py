"""The trophy roles across a stop of the bot after EVERY effect in turn.

An effect is what outlives the process: a post, a role added, a role taken, the
memory file replaced. Each case runs its ticks once with a stop after the first
effect, once with a stop after the second, and so on until they run through;
each time two new processes follow, one tick each, and the roles are checked.

Two of the sixteen entrants have a Discord account here (the winner and the
runner-up), which keeps a case at a few dozen stops."""

import pytest

import bot_restart_rig as B
import discord_collection_harness as H
import test_bot_restart_tournaments as T

WINNER, SECOND, PART, PART2, X2 = T.WINNER, T.SECOND, T.PART, T.PART2, T.X2


@pytest.fixture(autouse=True)
def only_the_loop(monkeypatch):
    """The functions of this loop alone, lifted once: a process is then cheap
    enough for a few hundred of them."""
    funcs = (T.FUNCS | {"_escape_md", "_escape_text"}) & B._NAMES
    assigns = (T.ASSIGNS | {"_TEXT_BREAKS", "_TEXT_URL", "_TEXT_LINE_MARK", "_TEXT_ALWAYS"}) & B._NAMES
    lines = B._SOURCE.split("\n")
    monkeypatch.setattr(B, "_SOURCE", "\n".join(
        line for node in H.lift(funcs, assigns, B._SOURCE).body for line in lines[node.lineno - 1:node.end_lineno]))


class Memory(B.Memory):
    world = None

    def _write(self):
        out = super()._write()
        if self.world is not None:
            self.world.effect()
        return out


class World(T.World):
    """`left` counts down with each effect; the process ends at 0."""

    def __init__(self, folder, **roles):
        super().__init__(folder, **roles)
        self.left, self.seen = None, []
        self.channel.send = self._counted(self.channel.send)
        for i in (101, 102):
            self.members[i]._call = self._counted(self.members[i]._call)

    def effect(self):
        self.seen.append((self.holds(1), self.holds(2)))
        if self.left is not None:
            self.left -= 1
            if self.left == 0:
                raise B.Killed("after this effect")

    def _counted(self, call):
        async def run(*a, **k):
            out = await call(*a, **k)
            self.effect()
            return out
        return run

    def process(self, memory=None):
        memory = memory or Memory(self.folder)
        rig = super().process(memory)
        memory.world = self
        return rig


def two(status, tid="t1"):
    """A tournament of sixteen, two of them with a Discord account."""
    t = T.tournament(status, tid=tid)
    for s in t["signups"][2:]:
        s["discord_id"] = None
    return t


def every_stop(tmp_path, build, ticks, check, at_least):
    """`ticks`: the watch answers of one process, one per tick. `at_least`:
    the stops the case must have had."""
    n, through = 0, False
    while not through:
        n += 1
        assert n < 200, "the ticks never ran through"
        folder = tmp_path / str(n)
        folder.mkdir()
        w = build(folder)
        w.seen, w.left, rig, stopped = [], n, None, False
        for watch in ticks:
            rig, stopped = w.poll(*watch, rig=rig)
            if stopped:
                break
        through, w.left = not stopped, None
        for m in w.members.values():
            m.fail = []
        for _ in range(2):
            w.poll(*ticks[-1])
        check(w, f"stop {n}")
    assert n > at_least, f"only {n - 1} stops: the case does not reach what it is for"


def test_one_win_gives_the_plain_role_wherever_the_bot_stops(tmp_path):
    def check(w, stop):
        assert (w.holds(1), w.holds(2)) == (sorted([WINNER, PART]), sorted([SECOND, PART])), stop
        assert not [h for h in w.seen if WINNER + X2 in h[0] or PART2 in h[0]], f"{stop}: (x2) in between"
        assert len(w.told(T.COMPLETE)) in (1, 2), stop
    every_stop(tmp_path, lambda f: World(f).began(two("running")), [[two("completed")]], check, 12)


def test_a_true_second_win_gives_x2_and_never_no_role_in_between(tmp_path):
    def check(w, stop):
        assert (w.holds(1), w.holds(2)) == (sorted([WINNER + X2, PART2]), sorted([SECOND + X2, PART2])), stop
        assert all(WINNER in h[0] or WINNER + X2 in h[0] for h in w.seen), f"{stop}: no winner's role in between"
    every_stop(tmp_path, lambda f: World(f, m101=[WINNER, PART], m102=[SECOND, PART]).began(two("running")),
               [[two("completed")]], check, 16)


def test_a_second_win_while_the_first_role_is_owed_gives_x2(tmp_path):
    """Discord refuses the winner's roles of the first tournament; the second
    one ends before they are given, and comes first in the feed."""
    def build(folder):
        w = World(folder).began(two("running"), two("running", "t2"))
        w.members[101].fail = [RuntimeError("500")] * 2
        return w

    def check(w, stop):
        assert (w.holds(1), w.holds(2)) == (sorted([WINNER + X2, PART2]), sorted([SECOND + X2, PART2])), stop
    every_stop(tmp_path, build, [[two("completed"), two("running", "t2")],
                                 [two("completed", "t2"), two("completed")]], check, 24)


def test_a_win_that_another_bot_gave_the_roles_for_stays_one_win(tmp_path):
    """This memory saw the tournament running; an hour later it is over, and
    another bot has given the roles."""
    def check(w, stop):
        assert (w.holds(1), w.holds(2)) == (sorted([WINNER, PART]), sorted([SECOND, PART])), stop
    every_stop(tmp_path, lambda f: World(f, m101=[WINNER, PART], m102=[SECOND, PART]).began(two("running")).away(3600),
               [[two("completed")]], check, 10)
