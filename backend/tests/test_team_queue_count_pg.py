"""GET /team/queue/count says how many players sit in open hosted 2v2 lobbies
without a password (in_lobbies), beside the players who search.

PostgreSQL through cf_pg, with the harness of test_match_hold_pg; the handler
is called as a function. The mutants are the patches lbstate, lbpass and
lbfresh of the batch.
"""

import os
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))
sys.path.insert(0, HERE)

import test_match_hold_pg as h  # noqa: E402
import main  # noqa: E402


async def _count(env):
    async with env.sm() as db:
        got = await main.team_queue_count(db=db)
    assert set(got) == {"searching", "in_lobbies"}, got
    return got["searching"], got["in_lobbies"]


async def _seat(env, status, lobby, silent):
    pid, steam = (await h.seed_players(env.conn, 1))[0]
    await h.queue_row(env.conn, "team", pid, steam, "")
    await env.conn.execute(
        "UPDATE team_queue SET status = $2, series_id = $3,"
        " last_polled = clock_timestamp() - make_interval(secs => $4) WHERE player_id = $1",
        pid, status, lobby, float(silent))


def test_the_count_says_who_sits_in_an_open_lobby(monkeypatch):
    """Each case against the numbers before it: a fresh member of an open
    lobby counts; one silent for 76 s, one behind a password, one of a started
    lobby and one whose lobby is gone do not, and none of them moves
    `searching`; a player who searches counts there alone."""
    async def body(env):
        for what, want, seat, lobby, silent in (
                ("a fresh member", (0, 1), "lobby", ("open", None), 0),
                ("fresh for 60 s", (0, 1), "lobby", ("open", None), 60),
                ("silent", (0, 0), "lobby", ("open", None), 76),
                ("a password", (0, 0), "lobby", ("open", "x"), 0),
                ("a started lobby", (0, 0), "lobby", ("active", None), 0),
                ("a lobby that is gone", (0, 0), "lobby", None, 0),
                ("a player who searches", (1, 0), "searching", None, 0),
                ("a silent searcher", (0, 0), "searching", None, 91)):
            before, lid = await _count(env), uuid.uuid4()
            if lobby is not None:
                await env.conn.execute(
                    "INSERT INTO team_lobbies (id, status, password_hash) VALUES ($1, $2, $3)", lid, *lobby)
            await _seat(env, seat, lid if seat == "lobby" else None, silent)
            after = await _count(env)
            assert (after[0] - before[0], after[1] - before[1]) == want, ("COUNT", what, before, after)
    h.run_env(monkeypatch, body, prefix="tqc1")
