"""The limits of a started FFA sitting in which a player may come back
(readmit_v1): a presence census under 3 s after the seat's last stored one is
answered and not written, one under 1 s after the seat's last answer is
refused before the lobby lock, none counts towards the writes cap, and the
first `lag` of a game (a seat sat a point out) is taken outside that cap.
Against a local PostgreSQL through cf_pg, one case schema per case; the clock
is cf_asm's.

Every assertion names its case in the first element of its message, as the
other assembly tests do. The cap itself, in a sitting before its start, is
S14 in test_ffa_assembly_pg.py.
"""

import asyncio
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


async def _version(env, lob, slot):
    """The seat row's version: a write that leaves every value as it was
    moves it too."""
    return await env.conn.fetchval(
        "SELECT xmin::text FROM ffa_assembly_seats WHERE lobby_id = $1 AND slot = $2",
        lob.lid, slot)


async def _unwritten(env, lob, slot, t, tag):
    """The seat's census at lobby age t answers 200 and writes nothing to its
    row. Returns the answer."""
    await env.at(lob, t)
    before, version = await env.seat(lob, slot), await _version(env, lob, slot)
    a = await _census_now(env, lob, slot, t)
    after = await env.seat(lob, slot)
    assert a.status == 200, (tag, t, a.status, a.body)
    assert after == before, (tag + " row", t, A._changed(before, after))
    assert await _version(env, lob, slot) == version, (tag + " no write", t)
    return a


def _timeless(a):
    return {k: v for k, v in a.body.items() if k not in ("server_age_ms", "admit_left_ms")}


def test_an_early_census_is_answered_and_not_written(monkeypatch):
    """AL2: 2 and 2.9 s after the last stored census the next gets the answer
    the stored one got, and nothing is written, `writes` and `census_at`
    included; at 3.1 s, and at 4.9 s (a census sent on time that came through
    faster than the one before it), it is stored."""
    async def body(env):
        lob = await R._rdm_lobby(env)
        for at, later in ((100.0, 2.0), (120.0, 2.9)):
            a = await _census(env, lob, SEAT, at)
            assert a.status == 200 and a["status"] == "start_ok", ("AL2 first", at, a)
            early = await _unwritten(env, lob, SEAT, at + later, "AL2 early")
            assert _timeless(early) == _timeless(a), ("AL2 same answer", later, a, early)
        for t in (140.0, 143.1, 148.0):
            a = await _census(env, lob, SEAT, t)
            assert a.status == 200, ("AL2 on time", t, a.status, a.body)
            assert (await env.seat(lob, SEAT))["census_at"] == env.now, ("AL2 stored", t)
    run_env(monkeypatch, body)


def test_the_next_census_after_the_start_says_so(monkeypatch):
    """AL6: seat 1's census is stored a second before another seat's `start`
    is granted. Its next one comes 2 s after its last, is not written, and
    its answer is the start."""
    async def body(env):
        lob = await env.lobby(4, admission=True, t=28.0)
        await env.set_lobby(lob, readmit_v1=True)
        await env.ready_all(lob, list(range(lob.n)))
        a = await _census(env, lob, SEAT, 29.0)
        assert a.status == 200 and a["status"] == "assembling", ("AL6 before the start", a)
        await env.at(lob, 30.0)
        a = await env.connect(lob, 0, "start")
        assert a["status"] == "start_ok", ("AL6 granted", a)
        await env.at(lob, 31.0)
        before = await env.seat(lob, SEAT)
        a = await _census_now(env, lob, SEAT, 31.0)
        after = await env.seat(lob, SEAT)
        assert a.status == 200 and a["status"] == "start_ok", ("AL6 told", a.status, a.body)
        assert a["start_n"] == lob.n and len(a["granted"]) == lob.n, ("AL6 whole answer", a.body)
        # What an early answer writes: the stamps of the first start_ok, while
        # they are empty, and nothing else.
        got = A._changed(before, after)
        assert before["start_ok_at"] is None and "start_ok_at" in got, ("AL6 stamp", got)
        assert got <= {"start_ok_at", "spawn_ok_at"}, ("AL6 nothing else", got)
        # The next one on time is written.
        a = await _census(env, lob, SEAT, 34.0)
        assert a.status == 200 and (await env.seat(lob, SEAT))["census_at"] == env.now, \
            ("AL6 stored", a)
    run_env(monkeypatch, body)


def test_a_loop_is_refused_before_the_lobby_lock(monkeypatch):
    """AL7: another session holds the lobby row. Half a second after the
    seat's last answer, a stored census's or an early one's, the next one
    answers 429: it never came to the lock. One and a half seconds after it
    the next one waits there until its time is spent (503, the control).
    Neither writes anything."""
    async def body(env):
        lob = await R._rdm_lobby(env)
        for t, stored, tag in ((100.0, True, "AL7 after a stored one"),
                               (102.0, False, "AL7 after an early one")):
            a = await _census(env, lob, SEAT, t)
            assert a.status == 200, (tag, a)
            assert ((await env.seat(lob, SEAT))["census_at"] == env.now) == stored, (tag, "stored")
            for wait, want in ((0.5, 429), (1.5, 503)):
                await env.at(lob, t + wait)
                before = await env.seat(lob, SEAT)
                conn, tr, _pid = await A._blocker(env, lob)
                try:
                    a = await _census_now(env, lob, SEAT, t + wait)
                finally:
                    await tr.rollback()
                    await conn.close()
                assert a.status == want, (tag, wait, a)
                assert await env.seat(lob, SEAT) == before, (tag + " row", wait)
        # Another seat's answers do not count for this one.
        await env.at(lob, 110.0)
        for slot in (SEAT, 2):
            a = await _census_now(env, lob, slot, 110.0)
            assert a.status == 200, ("AL7 each seat its own", slot, a)
    run_env(monkeypatch, body)


def test_an_early_answer_does_not_put_off_the_next_stored_census(monkeypatch):
    """AL10: a census is stored; an early one 2.5 s after it is answered. The
    refusal that follows ends 3 s after the stored one, when the next may be
    written, and not a second after the early answer: 2.9 s after it the seat
    is refused, 3.1 s after it its census is stored. After an answer 0.5 s
    after a stored one the second still counts from the answer."""
    async def body(env):
        lob = await R._rdm_lobby(env)
        a = await _census(env, lob, SEAT, 100.0)
        assert a.status == 200 and (await env.seat(lob, SEAT))["census_at"] == env.now, ("AL10 stored", a)
        await _unwritten(env, lob, SEAT, 102.5, "AL10 early")
        await env.at(lob, 102.9)
        await _refused(env, lob, SEAT, lambda: _census_now(env, lob, SEAT, 102.9), "AL10 still too early")
        a = await _census(env, lob, SEAT, 103.1)
        assert a.status == 200, ("AL10 its time has come", a.status, a.body)
        assert (await env.seat(lob, SEAT))["census_at"] == env.now, "AL10 stored again"
        main._ASM_LAST_ANSWERS.clear()            # as after a restart: the next goes to the lock
        await _unwritten(env, lob, SEAT, 103.6, "AL10 soon after a stored one")
        await env.at(lob, 104.4)
        await _refused(env, lob, SEAT, lambda: _census_now(env, lob, SEAT, 104.4), "AL10 a second from the answer")
        await _unwritten(env, lob, SEAT, 104.8, "AL10 a second later")
    run_env(monkeypatch, body)


def test_two_censuses_of_one_seat_at_the_same_moment(monkeypatch):
    """AL8: two are on their way at once and wait at the lobby lock together:
    one is written; the other is answered without a write, or refused."""
    async def body(env):
        lob = await R._rdm_lobby(env)
        await env.at(lob, 100.0)
        written, real = [], main._asm_census_write

        async def counted(*args, **kwargs):
            written.append(1)
            return await real(*args, **kwargs)
        env.mp.setattr(main, "_asm_census_write", counted)
        conn, tr, bpid = await A._blocker(env, lob)
        try:
            tasks = [asyncio.ensure_future(_census_now(env, lob, SEAT, 100.0)) for _ in (0, 1)]
            assert await A._waiting_on(env, bpid) >= 1, "AL8 at the lock"
            await asyncio.sleep(0.2)
        finally:
            await tr.rollback()
            await conn.close()
        got = sorted(a.status for a in await asyncio.gather(*tasks))
        assert got in ([200, 200], [200, 429]), ("AL8 answers", got)
        assert len(written) == 1, ("AL8 one written", len(written))
        assert (await env.seat(lob, SEAT))["census_at"] == env.now, "AL8 stored"
    run_env(monkeypatch, body)


def test_the_marks_are_bounded_and_lost_marks_do_no_harm(monkeypatch):
    """AL9: the process keeps one mark for each seat, at most
    ASM_ANSWER_MARKS of them (the oldest goes) and none longer than a minute.
    Without its mark (the api was restarted) a seat's next census goes to the
    lock and is answered."""
    async def body(env):
        lob = await R._rdm_lobby(env)
        env.mp.setattr(main, "ASM_ANSWER_MARKS", 3)

        def marked():
            return [lob.sids.index(sid) for lid, sid in main._ASM_LAST_ANSWERS if lid == lob.lid]
        for t, slot, want in ((100.0, 0, [0]), (110.0, 1, [0, 1]), (120.0, 0, [1, 0]),
                              (121.0, 2, [1, 0, 2]), (122.0, 3, [0, 2, 3]),
                              (180.5, 3, [2, 3]), (300.0, 1, [1])):
            a = await _census(env, lob, slot, t)
            assert a.status == 200 and marked() == want, ("AL9 marks", t, slot, a.status, marked())
        main._ASM_LAST_ANSWERS.clear()
        await _unwritten(env, lob, 1, 300.4, "AL9 restarted")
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
