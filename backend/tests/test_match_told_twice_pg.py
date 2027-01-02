"""One 1v1 game told under two names is recorded and paid once, against a real
PostgreSQL built from the migrations.

The name of a 1v1 game holds six digits: the number the room's two clients
share, or a client's own clock at the game's start. When both clients report
one game the names can differ, and unique_match (photon_room_id, player1_id,
player2_id) then sees two games. submit_match asks game_identity first: the same
room, the same two players and the same start are one game.

  B1  the second name is answered as already recorded, with the id of the
      recorded game, and every table reads the same before and after it: a
      shared number and a clock, two clocks, and the two seats the other way.
  B2  a ranked game told twice moves its series by one game, not two; without
      the question it ends the series (the control: what happened before).
  B3  two reports under two names racing: one match row, one duplicate.
  B4  two hours later it is still the same game.
  B5  a game that was voided is not paid when it is told again.
  B7  a true next game with the same cards, rounds and half points, on record
      a minute after the first, is a game of its own.
B2, B3 and B5 each have a planted change below that turns them.

Every expected word and number is written here. Shares the schema builder, the
fixtures and the DSN rule of test_title_ladder_hooks_live.py and the table
reader of test_match_duplicate_report_pg.py.
"""
import asyncio

import pytest

import main  # noqa: E402
import test_match_duplicate_report_pg as dup  # noqa: E402
import test_title_ladder_hooks_live as live  # noqa: E402
from test_title_ladder_hooks_live import opened  # noqa: E402,F401  (fixture)

harness = live.harness
P1, P2 = live.P1, live.P2
SHARED, CLOCK, OTHER_CLOCK, NEXT = "904417", "201455", "201457", "202030"   # 90:44:17 is no time of day
STARTS = {SHARED: "20:14:55", CLOCK: "20:14:55", OTHER_CLOCK: "20:14:57", NEXT: "20:20:30"}
CARDS = (("Quick Shot", "Huge"), ("Tank", "Brawler", "Leech", "Barrage", "Chase"))


def _told(token, *, room="told_twice", ranked=False, by=P1, swapped=False):
    """A report of a game that the first player won 5-2, with the start its
    seat's clock showed. `swapped` puts the same two players into the other seats."""
    body = dup._body(live._report_1v1(f"{room}_{token}_r7", ranked=ranked, duration=300))
    seats = [dict(body["player1"], cards=_picks(CARDS[0])), dict(body["player2"], cards=_picks(CARDS[1]))]
    rounds, points = [5, 2], [11, 6]
    if swapped:
        seats, rounds, points = seats[::-1], rounds[::-1], points[::-1]
    return dict(body, player1=seats[0], player2=seats[1], reported_by_steam_id=by,
                started_at=f"2026-12-20T{STARTS[token]}Z",
                p1_rounds_won=rounds[0], p2_rounds_won=rounds[1],
                p1_points_total=points[0], p2_points_total=points[1])


def _picks(names):
    return [{"card_name": n, "pick_order": i, "round_number": i} for i, n in enumerate(names, 1)]


async def _sql(schema, sql, *args):
    conn = await harness.connect_bound(live.DSN, schema)
    try:
        await conn.execute(sql, *args)
    finally:
        await conn.close()


async def _twice(first, again, *, ago=0, void=False):
    """`first`, then `again` as if it came `ago` seconds later: both answers, what
    the second changed in any table, the games recorded, the pair's series."""
    async with live._case() as (schema, sm):
        await live._seed(sm, wear={}, plain=(P1, P2))
        async with live._app(schema) as client:
            one = dup._ans(await client.post("/api/v1/matches", json=first))
            await _sql(schema, "UPDATE matches SET ended_at = ended_at - make_interval(secs => $1)", float(ago))
            if void:
                await _sql(schema, "UPDATE matches SET invalidated_at = NOW(), invalidation_reason = 'test'")
            before = await dup._tables(schema)
            two = dup._ans(await client.post("/api/v1/matches", json=again))
            after = await dup._tables(schema)
        return {"first": one, "again": two, "changed": dup._changed(before, after),
                "matches": await dup._count(schema, "SELECT count(*) FROM matches"),
                "series_games": await dup._count(
                    schema, "SELECT coalesce(sum(p1_series_wins + p2_series_wins), 0)::int FROM ranked_series"),
                "series_ended": await dup._count(
                    schema, "SELECT count(*) FROM ranked_series WHERE status = 'completed'")}


NAMES = {"a shared number, then a clock": (SHARED, CLOCK, False),
         "a clock, then a shared number": (CLOCK, SHARED, False),
         "two clocks": (CLOCK, OTHER_CLOCK, False),
         "two clocks, the seats the other way": (CLOCK, OTHER_CLOCK, True)}


@pytest.mark.parametrize("names", sorted(NAMES))
def test_pg_b1_one_game_under_two_names_is_recorded_once(opened, names):
    live._require_live_pg()
    one, two, swapped = NAMES[names]
    out = live._run(_twice(_told(one), _told(two, by=P2, swapped=swapped)))
    assert out["first"][1]["series_status"] == "none", out
    (s2, b), a = out["again"], out["first"][1]
    assert (s2, b["series_status"], b["message"]) == (200, "duplicate", "already recorded (duplicate)"), out
    assert (b["match_id"], b["winner_steam_id"]) == (a["match_id"], P1), out
    assert (b["xp_gained"], b["gold_gained"]) == (0, 0), out
    assert out["changed"] == {} and out["matches"] == 1, out


def test_pg_b2_a_ranked_game_told_twice_moves_its_series_once(opened):
    live._require_live_pg()
    out = live._run(_twice(_told(SHARED, room="ranked_told", ranked=True),
                           _told(CLOCK, room="ranked_told", ranked=True, by=P2)))
    assert out["first"][1]["series_status"] == "active", out
    # the answer is the reporter's: P2 lost the one game there is
    assert (out["again"][1]["series_status"], out["again"][1]["series_score"]) == ("duplicate", "0-1"), out
    assert out["changed"] == {}, out
    assert (out["matches"], out["series_games"], out["series_ended"]) == (1, 1, 0), out


def _without_the_question(monkeypatch):
    async def never(*_args, **_kw):
        return None
    monkeypatch.setattr(main._game_identity, "recorded_game", never)


def test_pg_control_without_the_question_the_second_name_ends_the_series(opened, monkeypatch):
    """RED BEFORE, kept as a control: the question away, one game told twice is
    two games and a finished series."""
    live._require_live_pg()
    _without_the_question(monkeypatch)
    out = live._run(_twice(_told(SHARED, room="ranked_told", ranked=True),
                           _told(CLOCK, room="ranked_told", ranked=True, by=P2)))
    assert out["again"][1]["series_status"] == "completed", out
    assert (out["matches"], out["series_games"], out["series_ended"]) == (2, 2, 1), out


def _race():
    """Two reports under two names at the same moment: both answers, the games on record."""
    async def _go():
        async with live._case() as (schema, sm):
            await live._seed(sm, wear={}, plain=(P1, P2))
            async with live._app(schema) as client:
                got = await asyncio.gather(
                    client.post("/api/v1/matches", json=_told(CLOCK)),
                    client.post("/api/v1/matches", json=_told(OTHER_CLOCK, by=P2)))
            return [dup._ans(r) for r in got], await dup._count(schema, "SELECT count(*) FROM matches")
    return live._run(_go())


def test_pg_b3_two_names_racing_record_one_game(opened):
    live._require_live_pg()
    (a, b), n = _race()
    assert (a[0], b[0], n) == (200, 200, 1), (a, b, n)
    assert sorted([a[1]["series_status"], b[1]["series_status"]]) == ["duplicate", "none"], (a, b)
    assert a[1]["match_id"] == b[1]["match_id"], (a, b)


def test_pg_planted_without_the_question_the_race_records_two(opened, monkeypatch):
    live._require_live_pg()
    _without_the_question(monkeypatch)
    (a, b), n = _race()
    assert (a[0], b[0], n) == (200, 200, 2), (a, b, n)
    assert (a[1]["series_status"], b[1]["series_status"]) == ("none", "none"), (a, b)


def test_pg_b4_two_hours_later_it_is_still_the_same_game(opened):
    live._require_live_pg()
    out = live._run(_twice(_told(CLOCK), _told(OTHER_CLOCK, by=P2), ago=7200))
    assert out["again"][1]["series_status"] == "duplicate" and out["matches"] == 1, out
    assert out["changed"] == {}, out


def test_pg_b5_a_voided_game_told_again_is_not_paid(opened):
    live._require_live_pg()
    out = live._run(_twice(_told(CLOCK), _told(OTHER_CLOCK, by=P2), void=True))
    assert out["again"][1]["series_status"] == "duplicate" and out["matches"] == 1, out
    assert out["changed"] == {}, out


def test_pg_planted_a_question_that_passes_over_voided_games_pays_again(opened, monkeypatch):
    live._require_live_pg()
    asked, end = main._game_identity._CANDIDATES, "         ORDER BY ended_at, id"
    assert asked["1v1"].count(end) == 1, asked["1v1"]
    monkeypatch.setitem(asked, "1v1", asked["1v1"].replace(end, "           AND invalidated_at IS NULL\n" + end))
    out = live._run(_twice(_told(CLOCK), _told(OTHER_CLOCK, by=P2), void=True))
    assert (out["again"][1]["series_status"], out["matches"]) == ("none", 2), out


def test_pg_b7_a_true_next_game_with_the_same_cards_and_numbers_is_recorded(opened):
    """RED while the cards were compared: the pair's next game, five and a half
    minutes on, came on record a minute after a first report that was slow."""
    live._require_live_pg()
    out = live._run(_twice(_told(CLOCK), _told(NEXT), ago=60))
    assert (out["again"][0], out["again"][1]["series_status"], out["matches"]) == (200, "none", 2), out
