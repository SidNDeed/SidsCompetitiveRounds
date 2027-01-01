"""Which series takes a pair's next 1v1 game when an open ASYNC tournament match
and a NEWER ordinary series stand side by side, against a real PostgreSQL built
from the migrations (main._find_current_active_series).

The one answer serves the preflight, the report's kind, the lock it takes and
the settling of the game, so each test asks the preflight and then reports.

  A1  the open async match takes the game, whether the newer ordinary series is
      at 0-0 or 1-0, and whether one of the two has Ranked switched off or not;
  A2  more newer ordinary series than the finder looks at do not hide it;
  A3  (control) a TIMED match is played in its own room only: outside it, and
      for a caller that names no room, the ordinary series is the answer.

Shares the world and the calls of test_report_room_kind_pg.py.
"""
import pytest

import test_title_ladder_hooks_live as live  # noqa: E402
from test_report_room_kind_pg import (  # noqa: E402
    P1, P2, ROOM, _bracket, _exec, _games, _match_row, _players, _preflight, _ranked_off,
    _report, _rows, _series, _verdict)
from test_title_ladder_hooks_live import opened  # noqa: E402,F401  (fixture)


async def _aged(sm, sid, minutes):
    await _exec(sm, "UPDATE ranked_series SET created_at = NOW() - make_interval(mins => CAST(:m AS integer))"
                    " WHERE id = :s", m=minutes, s=sid)


async def _world(sm, kind, wins=0, ordinary=1):
    """The pair, both seen with the mod, an open match of `kind` made ten
    minutes ago, and `ordinary` newer series of the two at `wins`-0."""
    ids = await _players(sm)
    await _exec(sm, "UPDATE players SET mod_seen_at = NOW()")
    tour = await _bracket(sm, kind, ids[P1], ids[P2])
    await _aged(sm, tour["series"], 10)
    newer = []
    for k in range(ordinary):
        newer.append(await _series(sm, ids[P1], ids[P2], p1_series_wins=wins))
        await _aged(sm, newer[-1], 5 - k)
    return ids, tour, [str(s) for s in newer]


async def _two_games(monkeypatch, *, off, wins=0, ordinary=1):
    async with live._case() as (_schema, sm):
        ids, tour, newer = await _world(sm, "async", wins, ordinary)
        if off:
            await _ranked_off(sm, ids[P2])
        pre = await _preflight(sm, monkeypatch, ROOM)
        got = [_verdict(await _report(sm, ROOM + s, ranked=not off)) for s in ("_120000_r1", "_120500_r2")]
        return {"pre": (pre["status"], pre.get("series_id")), "got": got, "games": await _games(sm),
                "row": await _match_row(sm, tour), "won": tour["sig"][ids[P1]], "sid": str(tour["series"]),
                "ordinary": sorted(await _rows(sm, "SELECT CAST(id AS text), status, p1_series_wins"
                                                   "  FROM ranked_series WHERE NOT is_tournament")),
                "as_made": sorted((s, "active", wins) for s in newer)}


def _assert_the_match_took_them(out):
    assert out["pre"] == ("exists", out["sid"]), out
    assert out["got"] == [(200, "active"), (200, "completed")], out
    assert [(g[1], g[2]) for g in out["games"]] == [(True, out["sid"])] * 2, out
    assert out["row"] == ("completed", out["won"]) and out["ordinary"] == out["as_made"], out


@pytest.mark.parametrize("wins", (0, 1))
@pytest.mark.parametrize("off", (True, False))
def test_pg_a1_a_newer_ordinary_series_does_not_hide_the_open_async_match(opened, monkeypatch, off, wins):
    """RED BEFORE. Setting off: the preflight answers not_ranked, both games are
    stored casual and the match stays ready. Both on: the ordinary series takes
    them and the match stays ready."""
    live._require_live_pg()
    _assert_the_match_took_them(live._run(_two_games(monkeypatch, off=off, wins=wins)))


def test_pg_a2_three_newer_ordinary_series_do_not_hide_it_either(opened, monkeypatch):
    """RED BEFORE: the finder reads three rows, and all three are ordinary."""
    live._require_live_pg()
    _assert_the_match_took_them(live._run(_two_games(monkeypatch, off=True, ordinary=3)))


def test_pg_a3_control_a_timed_match_does_not_come_first(opened, monkeypatch):
    """CONTROL: a private room, then an older client that names no room, then a
    report from the private room: the ordinary series each time."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            _ids, tour, newer = await _world(sm, "sync")
            pre = [await _preflight(sm, monkeypatch, room) for room in (ROOM, None)]
            await _report(sm, ROOM + "_120000_r1", ranked=True)
            return ([(p["status"], p["series_id"]) for p in pre], await _games(sm),
                    (await _match_row(sm, tour))[0], newer[0])
    pre, games, status, sid = live._run(_go())
    assert pre == [("exists", sid)] * 2 and status == "ready", (pre, status, sid)
    assert [(g[1], g[2]) for g in games] == [(True, sid)], games
