"""Which rooms the 1v1 report route accepts, and which games it records as
ranked (REPORT-ROOM-KIND and ASYNC-TOUR-CASUAL), against a real PostgreSQL
built from the migrations.

  K1  a room of another mode (team_, ovt_, ffa_, in any case) is refused with
      400 before the route takes the players' identity keys.
  K2  the server's own record of the room decides the kind: a room the 1v1
      queue issued, or a bracket match's own room, records a ranked game of
      exactly the pair it names, whatever the report says; a report that names
      anyone else is refused with 409. No record: as before.
  K3  a second delivery of the game that closed a bracket match answers
      "already recorded" and writes nothing; another game in that room is
      refused as before.
  K4  an OPEN bracket match of exactly this pair makes that match's games
      ranked in a private room, one player's Ranked setting off or not, in the
      report and in the preflight; nothing else does.

The rule that a game made ranked is asked again whether the ban void ended its
sitting is tested beside the other rules of that question, in
test_ban_sweep_writers_pg.py.

Each test's docstring says RED BEFORE (it fails on the tree without the change)
or CONTROL (it passes on both). Every expected word and number is written here,
none is read from the module under test. Shares the schema builder, the
fixtures and the DSN rule of test_title_ladder_hooks_live.py.
"""
import hashlib
import hmac
import uuid

from sqlalchemy import text

import main  # noqa: E402
import test_title_ladder_hooks_live as live  # noqa: E402
from test_match_duplicate_report_pg import _changed, _tables  # noqa: E402
from test_title_ladder_hooks_live import hook_calls, opened  # noqa: E402,F401  (fixtures)

P1, P2, P3, P4, BETTOR = live.P1, live.P2, live.P3, live.P4, live.BYSTANDER
KEY = "report-room-kind-test-key"
CLOSED = (409, "Tournament match is closed")
OTHERS = (409, "this room was issued to other players")


# -- the world ---------------------------------------------------------------

async def _players(sm):
    return await live._seed(sm, wear={}, plain=(P1, P2, P3, P4, BETTOR))


async def _exec(sm, sql, **params):
    async with sm() as db:
        await db.execute(text(sql), params)
        await db.commit()


async def _rows(sm, sql, **params):
    async with sm() as db:
        return [tuple(r) for r in (await db.execute(text(sql), params)).all()]


async def _ranked_off(sm, pid):
    await _exec(sm, "UPDATE players SET ranked_enabled = FALSE WHERE id = :p", p=pid)


async def _issue(sm, room, a, b):
    """The row /queue/ready writes when it issues a 1v1 room."""
    await _exec(sm, "INSERT INTO issued_room_regions (room_name, region, player1_id, player2_id)"
                    " VALUES (:r, 'eu', :a, :b)", r=room, a=a, b=b)


async def _series(sm, a, b, **extra):
    sid = uuid.uuid4()
    async with sm() as db:
        await live._insert(db, "ranked_series", dict(
            {"id": sid, "player1_id": a, "player2_id": b, "status": "active"}, **extra))
        await db.commit()
    return sid


async def _bracket(sm, kind, a, b, status="ready"):
    """A running tournament of `kind` with one first-round match of a and b in
    `status`, as its activation leaves it: both signups, the series, the room."""
    tid, mid, s1, s2 = (uuid.uuid4() for _ in range(4))
    room = "sct-" + mid.hex[:12]
    async with sm() as db:
        await live._insert(db, "tournaments", {"id": tid, "kind": kind, "status": "running"})
        for sig, pid in ((s1, a), (s2, b)):
            await live._insert(db, "tournament_signups",
                               {"id": sig, "tournament_id": tid, "player_id": pid})
        await db.commit()
    sid = await _series(sm, a, b, is_tournament=True, tournament_id=tid)
    async with sm() as db:
        await live._insert(db, "tournament_matches", {
            "id": mid, "tournament_id": tid, "round": 1, "bracket_side": "W", "slot_idx": 0,
            "p1_signup_id": s1, "p2_signup_id": s2, "status": status,
            "series_id": sid, "photon_room_name": room})
        await db.commit()
    return {"match": mid, "series": sid, "room": room, "sig": {a: s1, b: s2}}


# -- the calls ----------------------------------------------------------------

def _verdict(res):
    answer, exc, _lines = res
    if exc is None:
        return 200, answer.series_status
    return getattr(exc, "status_code", None), getattr(exc, "detail", repr(exc))


async def _report(sm, room, *, a=P1, b=P2, a_wins=True, ranked=False):
    return await live._submit(sm, main.submit_match,
                              live._report_1v1(room, a=a, b=b, a_wins=a_wins, ranked=ranked))


async def _preflight(sm, monkeypatch, room, a=P1, b=P2):
    lo, hi = sorted([a, b])
    sig = hmac.new(KEY.encode(), f"preflight:{lo}:{hi}".encode(), hashlib.sha256).hexdigest()
    with monkeypatch.context() as mp:
        mp.setattr(main, "MATCH_HMAC_SECRET", KEY)
        async with sm() as db:
            answer, exc, _lines = await live._call(
                main.series_preflight, p1_steam_id=a, p2_steam_id=b, sig=sig,
                p1_name=None, p2_name=None, room_id=room, db=db)
    assert exc is None, exc
    return answer


async def _games(sm):
    """Every recorded game: (room id, ranked, series id as text or None)."""
    return await _rows(sm, "SELECT photon_room_id, is_ranked, CAST(series_id AS text)"
                           "  FROM matches ORDER BY photon_room_id")


async def _ratings(schema):
    _ladder, econ = await live._look(schema)
    return {r[0]: r[1] for r in econ["glicko_ratings"]}, econ["rating_history"]


async def _match_row(sm, tour):
    return (await _rows(sm, "SELECT status, winner_signup_id FROM tournament_matches WHERE id = :m",
                        m=tour["match"]))[0]


# -- K1: rooms of the other modes ---------------------------------------------

OTHER_MODE = (
    ("ovt_0a1b2c3d4e5f_120000_r3", "1v2 matches must use /ovt/matches endpoint"),
    ("OVT_0a1b2c3d4e5f_120000_r3", "1v2 matches must use /ovt/matches endpoint"),
    ("ffa_0a1b2c3d4e5f_120000_r1", "FFA matches must use /ffa/matches endpoint"),
    ("FFA_0a1b2c3d4e5f_120000_r1", "FFA matches must use /ffa/matches endpoint"),
    ("TEAM_0a1b2c3d4e5f_120000_r1", "2v2 matches must use /team/matches endpoint"),
)


def test_pg_k1_a_room_of_another_mode_is_refused_before_the_players_are_locked(opened, monkeypatch):
    """RED BEFORE: each of the five answers 200 and writes a match row."""
    live._require_live_pg()
    real, locked = main._identity_lock_many, []

    async def _spy(db, sids, **kw):
        locked.append(tuple(sids))
        return await real(db, sids, **kw)

    async def _go():
        async with live._case() as (schema, sm):
            await _players(sm)
            monkeypatch.setattr(main, "_identity_lock_many", _spy)
            before, got = await _tables(schema), []
            for room, _detail in OTHER_MODE:
                got.append(_verdict(await _report(sm, room, ranked=True)))
            return got, _changed(before, await _tables(schema))
    got, changed = live._run(_go())
    assert got == [(400, detail) for _room, detail in OTHER_MODE], got
    assert len(got) == 5 and locked == [] and changed == {}, (locked, changed)


def test_pg_k1_control_the_rooms_of_1v1_games_are_accepted(opened):
    """CONTROL: team_ in lower case was refused before; a queue room, a bracket
    name without a match, a private code and a name with "ffa_" inside it are
    recorded."""
    live._require_live_pg()
    rooms = ("ranked_0a1b2c3d4e5f_120000_r1", "sct-0a1b2c3d4e5f_120000_r1",
             "KQZRWA_120000_r1", "my_ffa_room_120000_r1")

    async def _go():
        async with live._case() as (_schema, sm):
            await _players(sm)
            team = _verdict(await _report(sm, "team_0a1b2c3d4e5f_120000_r1", ranked=True))
            got = [_verdict(await _report(sm, r, ranked=True))[0] for r in rooms]
            return team, got, [g[0] for g in await _games(sm)]
    team, got, stored = live._run(_go())
    assert team == (400, "2v2 matches must use /team/matches endpoint"), team
    assert got == [200, 200, 200, 200] and sorted(stored) == sorted(rooms), (got, stored)
