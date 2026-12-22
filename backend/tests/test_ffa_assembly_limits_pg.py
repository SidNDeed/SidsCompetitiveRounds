"""The limits of a started FFA sitting in which a player may come back
(readmit_v1): its presence censuses are spaced by a floor under the client's
own five seconds and do not count towards the writes cap, and the first `lag`
of a game (a seat sat a point out) is taken outside that cap. Against a local
PostgreSQL through cf_pg, one case schema per case; the clock is cf_asm's.

Every assertion names its case in the first element of its message, as the
other assembly tests do. The cap itself, in a sitting before its start, is
S14 in test_ffa_assembly_pg.py.
"""

import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import main  # noqa: E402
import test_ffa_assembly_pg as A  # noqa: E402
import test_ffa_readmit_pg as R  # noqa: E402

SEAT = 1
CAP = main.ASM_WRITES_CAP


def run_env(monkeypatch, body):
    A.run_env(monkeypatch, body, prefix="asl")


async def _census_now(env, lob, slot, t):
    """The seat's own census, listing every seat, with the clock already at
    lobby age t."""
    return await env.census_of(lob, slot, list(range(lob.n)),
                               seen_age_ms=max(0, int(t * 1000) - 100))


async def _census(env, lob, slot, t):
    """The same, after the clock is moved to t (env.at moves the lobby's
    stored stamps with it)."""
    await env.at(lob, t)
    return await _census_now(env, lob, slot, t)


async def _lag(env, lob, slot, game, k=1):
    return await env.connect(lob, slot, "lag", game=game, k=k, why="timeout")


async def _refused(env, lob, slot, post, tag):
    """`post`, which moves no clock, answers 429 and leaves the seat's row as
    it was."""
    before = await env.seat(lob, slot)
    a = await post()
    after = await env.seat(lob, slot)
    assert a.status == 429, (tag, a.status, a.body)
    assert after == before, (tag + " row", A._changed(before, after))


def _arrivals(seed, first, count):
    """The arrival times of `count` posts sent every 5 s, each 0 to 0.4 s on
    its way (so 4.6 to 5.4 s apart), about one in thirty lost."""
    rnd = random.Random(seed)
    out = []
    for i in range(count):
        way, lost = rnd.uniform(0.0, 0.4), rnd.random() < 1 / 30
        if not lost:
            out.append(first + 5.0 * i + way)
    return out


async def _until_the_start(env, lob):
    """What one seat's client posts from the lock to its first game: the
    receipts, a census every 2 s, its `start`, its `started`. Returns their
    number."""
    n = 0

    async def post(t, step, **kw):
        nonlocal n
        await env.at(lob, t)
        a = await env.connect(lob, SEAT, step, **kw)
        assert a.status == 200, ("AL1 before the start", step, a)
        n += 1

    await post(1.0, "lock_seen")
    await post(6.0, "countdown")
    await post(7.0, "attempt", attempt=1, phase="leave")
    await post(8.0, "attempt", attempt=1, phase="connect")
    await post(10.0, "arrived", region=lob.region, actor=1 + SEAT, count=lob.n)
    for i in range(9):
        a = await _census(env, lob, SEAT, 12.0 + 2.0 * i)
        assert a.status == 200, ("AL1 before the start", "census", i, a)
        n += 1
    await A._full_grant(env, lob, 30.0)
    await post(30.5, "start")
    await post(34.0, "started")
    return n


def test_one_seats_forty_minutes(monkeypatch):
    """AL1: 40 minutes and 30 games of one seat through the routes. No census
    that is sent on time is refused, each is stored, none counts towards the
    cap, and a point sat out in game 10, 20 and 30 is recorded each time."""
    arrivals = _arrivals(1222, 60.0, 480)
    gaps = [b - a for a, b in zip(arrivals, arrivals[1:])]
    assert 440 <= len(arrivals) < 480 and min(gaps) >= 4.6, ("AL1 fixture", len(arrivals))
    assert sum(1 for g in gaps if g < main.ASM_PRESENCE_PERIOD_S) > 150, "AL1 fixture early posts"

    async def body(env):
        lob = await env.lobby(5, admission=True, t=0.0)
        await env.set_lobby(lob, readmit_v1=True)
        sent = await _until_the_start(env, lob)
        assert sent == 16 and (await env.seat(lob, SEAT))["writes"] == sent, \
            ("AL1 writes before the start", sent)
        refused, unstored, game, lagged = [], [], 1, []
        for t in arrivals:
            now_game = 1 + int((t - 60.0) // 80.0)
            if now_game != game:
                game = now_game
                await env.set_lobby(lob, games_played=game - 1)
            a = await _census(env, lob, SEAT, t)
            if a.status != 200:
                refused.append((round(t, 2), a.status))
            elif (await env.seat(lob, SEAT))["census_at"] != env.now:
                unstored.append(round(t, 2))
            if game in (10, 20, 30) and game not in lagged:
                a = await _lag(env, lob, SEAT, game)
                assert a.status == 200, ("AL1 lag", game, a.status, a.body)
                lagged.append(game)
        assert refused == [], ("AL1 refused", len(refused), refused[:3])
        assert unstored == [], ("AL1 stored", unstored[:3])
        s = await env.seat(lob, SEAT)
        assert lagged == [10, 20, 30] and s["lag_games"] == lagged, ("AL1 lag games", s["lag_games"])
        assert s["writes"] == sent + len(lagged), ("AL1 writes", s["writes"], sent)
    run_env(monkeypatch, body)


def test_a_census_is_refused_only_under_the_floor(monkeypatch):
    """AL2: 2 and 2.9 s after the last stored census the next answers 429 and
    writes nothing; at 3.0 s, and at 4.9 s (a census sent on time that came
    through faster than the one before it), it is stored."""
    async def body(env):
        lob = await R._rdm_lobby(env)
        a = await _census(env, lob, SEAT, 100.0)
        assert a.status == 200, ("AL2 first", a)
        for t in (102.0, 102.9):
            await env.at(lob, t)
            await _refused(env, lob, SEAT, lambda: _census_now(env, lob, SEAT, t), "AL2 under the floor")
        for t in (103.0, 107.9):
            a = await _census(env, lob, SEAT, t)
            assert a.status == 200, ("AL2 from the floor on", t, a.status, a.body)
            assert (await env.seat(lob, SEAT))["census_at"] == env.now, ("AL2 stored", t)
    run_env(monkeypatch, body)


def test_the_first_lag_of_a_game_is_outside_the_cap(monkeypatch):
    """AL3: a seat far over the cap, the lobby at game 5. `lag` for the
    current game, the one before and the one after is taken, once each; a
    repeat, a game further off and every other step answer 429 and write
    nothing."""
    async def body(env):
        lob = await R._rdm_lobby(env)
        await env.at(lob, 400.0)
        await env.set_lobby(lob, games_played=4)
        await env.set_seat(lob, SEAT, writes=400)
        await _refused(env, lob, SEAT, lambda: _lag(env, lob, SEAT, 7), "AL3 two ahead")
        await _refused(env, lob, SEAT, lambda: _lag(env, lob, SEAT, 3), "AL3 two back")
        await _refused(env, lob, SEAT, lambda: _lag(env, lob, SEAT, 2), "AL3 three back")
        for step, kw in (("started", {}), ("lock_seen", {}), ("entered", {"game": 5})):
            await _refused(env, lob, SEAT, lambda: env.connect(lob, SEAT, step, **kw), "AL3 other step")
        want = []
        for n, (game, tag) in enumerate(((5, "AL3 current"), (4, "AL3 one back"), (6, "AL3 one ahead"))):
            a = await _lag(env, lob, SEAT, game)
            assert a.status == 200, (tag, a.status, a.body)
            want = sorted(want + [game])
            s = await env.seat(lob, SEAT)
            assert s["lag_games"] == want and s["writes"] == 401 + n, (tag, s["lag_games"], s["writes"])
            await _refused(env, lob, SEAT, lambda: _lag(env, lob, SEAT, game, k=2), "AL3 repeat")
    run_env(monkeypatch, body)


def test_under_the_cap_lag_is_as_before(monkeypatch):
    """AL4: in the same sitting under the cap a repeat is answered 200 and
    counted, and any game is taken; the write that finds 170 is refused."""
    async def body(env):
        lob = await R._rdm_lobby(env)
        await env.at(lob, 400.0)
        await env.set_lobby(lob, games_played=4)
        await env.set_seat(lob, SEAT, writes=CAP - 3)
        for game, want in ((5, [5]), (5, [5]), (9, [5, 9])):
            a = await _lag(env, lob, SEAT, game)
            s = await env.seat(lob, SEAT)
            assert a.status == 200 and s["lag_games"] == want, ("AL4 taken", game, a, s["lag_games"])
        assert s["writes"] == CAP, ("AL4 counted", s["writes"])
        await _refused(env, lob, SEAT, lambda: _lag(env, lob, SEAT, 5), "AL4 repeat at the cap")
    run_env(monkeypatch, body)


def test_every_other_sitting_keeps_the_cap(monkeypatch):
    """AL5: a started sitting without readmit_v1, and one with it before its
    start: a census counts towards the cap and is not spaced, and at 170
    writes a census and a first `lag` both answer 429 and write nothing."""
    async def body(env):
        plain = await R._rdm_lobby(env, flag=False)
        waiting = await env.lobby(4, admission=True, t=30.0)
        await env.set_lobby(waiting, readmit_v1=True)
        for lob, tag in ((plain, "AL5 no return"), (waiting, "AL5 not started")):
            await env.at(lob, 38.0)
            await env.set_seat(lob, SEAT, writes=CAP - 2)
            for n in (1, 2):
                a = await _census(env, lob, SEAT, 38.0)
                s = await env.seat(lob, SEAT)
                assert a.status == 200 and s["writes"] == CAP - 2 + n, (tag + " counts", a, s["writes"])
            await _refused(env, lob, SEAT, lambda: _census_now(env, lob, SEAT, 38.0), tag + " census")
            await _refused(env, lob, SEAT, lambda: _lag(env, lob, SEAT, 1), tag + " lag")
    run_env(monkeypatch, body)
