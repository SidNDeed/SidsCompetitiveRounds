"""The rule about short games in a bracket (board R-051's step inside a
tournament), through the report route, against a PostgreSQL built from the
migrations (the harness of test_report_room_kind_pg; the data invented).

Two ranked games under 60 seconds of one pair are both voided, as before. In a
bracket the SERIES is not: an open one gives the voided game back and the next
game counts, a decided one stands. Every expected number is written here.
"""
import pytest

import main
import modlog
import test_report_room_kind_pg as K
import test_title_ladder_hooks_live as live
from test_title_ladder_hooks_live import opened  # noqa: F401  (fixture)

P1, P2, BETTOR = K.P1, K.P2, K.BETTOR
SHORT, LONG = 40, 300


async def _play(sm, room, *games, at=115000):
    """(the winner, the seconds) of each game, reported in turn -> each answer's word."""
    said = []
    for n, (who, seconds) in enumerate(games):
        report = live._report_1v1("%s_%d_r1" % (room, at + 100 * n), a=P1, b=P2, a_wins=who == P1,
                                  ranked=True, duration=seconds)
        code, word = K._verdict(await live._submit(sm, main.submit_match, report))
        assert code == 200, word
        said.append(word)
    return said


async def _begin(sm, kind):
    ids = await K._players(sm)
    t = await K._bracket(sm, kind, ids[P1], ids[P2])
    return ids, t, t["room"] if kind == "sync" else "KQZRWA"


async def _series(sm, sid):
    return (await K._rows(sm, "SELECT status, p1_series_wins, p2_series_wins, winner_id, invalidated_at IS NOT NULL"
                              "  FROM ranked_series WHERE id = :s", s=sid))[0]


async def _voided(sm):
    return [r[0] for r in await K._rows(sm, "SELECT invalidated_at IS NOT NULL FROM matches ORDER BY photon_room_id")]


async def _records(sm):
    return await K._rows(sm, "SELECT admin_steam_id, target_series_id, details, affected_steam_ids FROM admin_actions"
                             " WHERE action = 'bracket_games_void' ORDER BY id")


@pytest.mark.parametrize("kind", ["async", "sync"])
def test_an_open_bracket_series_gives_the_voided_game_back_and_the_next_games_count(opened, kind):
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            ids, t, room = await _begin(sm, kind)
            async with sm() as db:
                await live._insert(db, "bets", {"player_id": ids[BETTOR], "series_id": t["series"],
                                                "bet_on_player_id": ids[P1], "amount": 10, "odds_multiplier": 2.0})
                await db.commit()
            await K._exec(sm, "UPDATE players SET gold_spent = 10 WHERE id = :p", p=ids[BETTOR])
            assert await _play(sm, room, (P1, SHORT), (P1, SHORT)) == ["active", "invalidated"]
            assert await _voided(sm) == [True, True]
            assert await _series(sm, t["series"]) == ("active", 0, 0, None, False)
            assert await K._match_row(sm, t) == ("ready", None)
            assert await K._rows(sm, "SELECT settled_at FROM bets") == [(None,)]
            (rec,) = await _records(sm)
            assert rec[:2] == ("system", t["series"]) and sorted(rec[3]) == sorted([P1, P2])
            assert (rec[2]["open"], rec[2]["score_before"], rec[2]["score_after"]) == (True, "1-0", "0-0")
            assert len(rec[2]["match_ids"]) == 2
            assert await _play(sm, room, (P1, LONG), (P1, LONG), at=120000) == ["active", "completed"]
            assert await _series(sm, t["series"]) == ("completed", 2, 0, ids[P1], False)
            assert await K._match_row(sm, t) == ("completed", t["sig"][ids[P1]])
            assert (await K._rows(sm, "SELECT settlement_kind FROM bets")) == [("won",)]
            assert len(await _records(sm)) == 1
    live._run(_go())


def test_only_the_voided_game_is_given_back(opened):
    """P1 took the short game, P2 a whole one: P2's stands, and his next one decides."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            ids, t, room = await _begin(sm, "async")
            assert await _play(sm, room, (P1, SHORT), (P2, LONG), (P1, SHORT), (P2, LONG)) == [
                "active", "active", "invalidated", "completed"]
            assert await _voided(sm) == [True, False, True, False]
            assert await _series(sm, t["series"]) == ("completed", 0, 2, ids[P2], False)
            assert await K._match_row(sm, t) == ("completed", t["sig"][ids[P2]])
    live._run(_go())


def test_a_decided_bracket_series_stands_when_its_game_is_voided_later(opened):
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            ids, t, room = await _begin(sm, "async")
            assert await _play(sm, room, (P1, SHORT), (P1, LONG)) == ["active", "completed"]
            assert await _play(sm, "KQZRWC", (P2, SHORT)) == ["invalidated"]
            assert await _series(sm, t["series"]) == ("completed", 2, 0, ids[P1], False)
            assert await K._match_row(sm, t) == ("completed", t["sig"][ids[P1]])
            (rec,) = await _records(sm)
            assert (rec[2]["open"], rec[2]["score_before"], rec[2]["score_after"]) == (False, "2-0", "2-0")
    live._run(_go())


@pytest.mark.parametrize("status", ["forfeit", "double_forfeit"])
def test_a_match_that_ended_without_a_decided_series_keeps_its_score(opened, status):
    """The deadline ended the match at 1-0 and left the series 'active'. The pair's next short game, in an
    ordinary series, voids the first one; the finished match keeps its score, and the log says that it was over."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            ids, t, room = await _begin(sm, "async")
            assert await _play(sm, room, (P1, SHORT)) == ["active"]
            await K._exec(sm, "UPDATE tournament_matches SET status = :st, winner_signup_id = :w, ended_at = NOW()"
                              " WHERE id = :m", st=status, w=t["sig"][ids[P1]], m=t["match"])
            assert await _series(sm, t["series"]) == ("active", 1, 0, None, False)
            assert await _play(sm, "KQZRWC", (P1, SHORT)) == ["invalidated"]
            assert await _voided(sm) == [True, True]
            assert await _series(sm, t["series"]) == ("active", 1, 0, None, False)
            assert await K._match_row(sm, t) == (status, t["sig"][ids[P1]])
            (rec,) = await _records(sm)
            assert rec[1] == t["series"]
            assert (rec[2]["open"], rec[2]["score_before"], rec[2]["score_after"]) == (False, "1-0", "1-0")
    live._run(_go())


def test_control_an_ordinary_series_is_voided_with_its_game_as_before(opened):
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            ids = await K._players(sm)
            sid = await K._series(sm, ids[P1], ids[P2])
            assert await _play(sm, "KQZRWD", (P1, SHORT), (P1, SHORT)) == ["active", "invalidated"]
            assert await _series(sm, sid) == ("active", 1, 0, None, True) and await _records(sm) == []
    live._run(_go())


def test_the_log_says_it_in_one_sentence():
    d = {"match_ids": ["a", "b"], "open": True, "score_before": "1-0", "score_after": "0-0"}
    assert modlog.sentence("bracket_games_void", d) == (
        "The rule about short games voided 2 games of a pair in a tournament match."
        " Their series goes on at 0-0 (it was 1-0).")
    assert modlog.sentence("bracket_games_void", dict(d, open=False, score_before="2-0")) == (
        "The rule about short games voided 2 games of a pair in a tournament match."
        " Their match was over before, and its series stands at 2-0.")
