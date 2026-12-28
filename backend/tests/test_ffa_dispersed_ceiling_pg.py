"""The dispersed close's hard ceiling counts from the last recorded game's
end, against PostgreSQL.

A sitting goes on for as long as its players play, so a lobby may be older
than three hours while a game runs in it. A game that has been running for
over an hour is kept by its players' in-match pings; the ceiling ends that
only after three hours without a recorded end (first-to-5; longer for a
longer race). It bounds a client that goes on naming a finished lobby.

Every case is one real pass of the janitor loop. Needs CF_TEST_PG_DSN, as
test_qclose1_pg does. All ids are invented.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))

import main  # noqa: E402
import test_ffa_poll_cleanup_pg as fpc  # noqa: E402
import test_qclose1_pg as q  # noqa: E402

CLOSED = ("completed", "dispersed_close", 0)
KEPT = ("active", None, 3)


async def sitting(env, key, ended_s, *, pinged):
    """Three seats locked 3 h 10 min ago, the last game recorded `ended_s`
    ago; `pinged`: a client has just said that it is in this lobby's game."""
    lob = await fpc.long_sitting(env, key, ended_s)
    if pinged:
        main._in_match_touch(str(lob.lid))
    return lob


async def state(env, lob):
    r = await env.lobby_row(lob)
    return r["status"], r["dissolve_path"], await fpc.seat_rows(env, lob)


def test_the_ceiling_counts_from_the_last_recorded_end(monkeypatch):
    async def body(env):
        env.mp.setattr(main, "_in_match_seen", {})
        playing = await sitting(env, "playing", 3700, pinged=True)
        silent = await sitting(env, "silent", 3700, pinged=False)
        stale = await sitting(env, "stale", 3 * fpc.HOUR + 300, pinged=True)
        await q.tick(env, main.queue_cleanup_loop)
        # The game that runs in a lobby of 3 h 10 min keeps lobby and seats.
        assert await state(env, playing) == KEPT
        assert any("dispersed close VETOED" in ln and str(playing.lid) in ln for ln in env.lines)
        # Without a ping the 60-minute window closes it, as before.
        assert await state(env, silent) == CLOSED
        # Three hours after the last end a ping keeps it no more.
        assert await state(env, stale) == CLOSED
    q.run(monkeypatch, body)


def test_mutant_the_ceiling_from_the_creation_is_red(monkeypatch):
    async def body(env):
        env.mp.setattr(main, "_in_match_seen", {})
        playing = await sitting(env, "playing", 3700, pinged=True)
        await q.tick(env, q.mutant(main.queue_cleanup_loop, "MAX(pc.ended_at)",
                                   "MAX(CASE WHEN FALSE THEN pc.ended_at END)"))
        got = await state(env, playing)
        print("RED ceiling-from-the-creation", got)
        assert got == CLOSED, got
    q.run(monkeypatch, body)
