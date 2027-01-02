"""GROUP-ENDS part 10, 1v1: a finished RANKED game has a winner with at least
four rounds.

Five is a game played out. Four is a leave at match point, which counts on
purpose: the client sends it as it stands (4-0 to 4-3), and a 4-4 as the 5-4 it
awards. Below four no released client sends a report; the server took 2-1 as a
finished ranked game. The staff's list holds such a report first
(REPORT_UNFINISHED), then the answer is 409, which a client takes as final; it
is 503 when nothing holds it, and the client repeats. A casual game keeps no
such bar, and a repeat of a game on record is answered as recorded, whatever its
score. What staff see of such a report, and what a deletion leaves of it:
test_delete_held_1v1_reports_pg.py. Needs CF_TEST_PG_DSN.
"""

import pytest

import main  # noqa: E402
import test_leave_free_1_pg as LF  # noqa: E402
import test_report_room_kind_pg as kinds  # noqa: E402
import test_title_ladder_hooks_live as live  # noqa: E402
from test_match_duplicate_report_pg import _changed, _tables  # noqa: E402
from test_title_ladder_hooks_live import hook_calls, opened  # noqa: E402,F401  (fixtures)

P1, P2 = live.P1, live.P2
NEW = "76561190035499998"       # an account that this server has never seen
REASON = ("Not recorded: a finished ranked game has a winner with at least four rounds. "
          "The report is kept for the staff.")
REFUSED, NOT_KEPT = (409, REASON), (503, "report_not_kept")
FLOOR = "max(report.p1_rounds_won, report.p2_rounds_won) < 4"
HELD = 'if _kept not in ("recorded", "variant", "already"):'


def _rep(room, p1, p2, ranked=True, a=P1, b=P2):
    return live._report_1v1(room, a=a, b=b, ranked=ranked).model_copy(
        update={"p1_rounds_won": p1, "p2_rounds_won": p2})


async def _world(sm, room="ranked_ge10"):
    """The two players and the queue room this server issued to them."""
    ids = await kinds._players(sm)
    await kinds._issue(sm, room, ids[P1], ids[P2])
    return ids


async def _send(sm, rep, fn=None):
    return kinds._verdict(await live._submit(sm, fn or main.submit_match, rep))


async def _held(sm):
    """The staff's list: (mode, reason, http status, state, room, reporter, whether the
    reporter is the row's group, how many accounts it names, the score)."""
    return await kinds._rows(sm, (
        "SELECT q.mode, q.reason, q.http_status, q.status, q.photon_room_id, p.steam_id,"
        "       q.group_id = q.reporter_id, cardinality(q.player_ids),"
        "       (q.payload->>'p1_rounds_won') || '-' || (q.payload->>'p2_rounds_won')"
        "  FROM match_report_quarantine q LEFT JOIN players p ON p.id = q.reporter_id"
        " ORDER BY q.created_at, q.id"))


def _row(room, score, reporter=P1, named=2):
    return ("1v1", "unfinished_game", 409, "pending", room, reporter, True, named, score)


async def _one(p1, p2, *, ranked=True, fn=None, a=P1, b=P2, room="ranked_ge10_120000_r%d"):
    """The answer to one report, by default from the pair's ranked room, and what it left:
    (answer, the tables it changed, the games, the staff's list)."""
    async with live._case() as (schema, sm):
        await _world(sm)
        before = await _tables(schema)
        ans = await _send(sm, _rep(room % (p1 + p2), p1, p2, ranked, a, b), fn)
        return ans, _changed(before, await _tables(schema)), await kinds._games(sm), await _held(sm)


def nothing_holds_it(monkeypatch, word):
    async def keeper(*_a, **_kw):
        return word
    monkeypatch.setattr(main, "_quarantine_report", keeper)


@pytest.mark.parametrize("ranked", [True, False], ids=["says-ranked", "says-casual"])
@pytest.mark.parametrize("p1,p2", [(2, 1), (0, 3), (1, 0)])
def test_pg_a_ranked_game_below_four_is_held_for_the_staff_and_refused(opened, hook_calls, p1, p2, ranked):
    """The room's own record makes the game ranked, whatever the report says."""
    live._require_live_pg()
    ans, changed, games, held = live._run(_one(p1, p2, ranked=ranked))
    assert ans == REFUSED and set(changed) == {"match_report_quarantine"} and games == [], (ans, changed, games)
    assert held == [_row("ranked_ge10_120000_r%d" % (p1 + p2), "%d-%d" % (p1, p2))]
    assert hook_calls == []


@pytest.mark.parametrize("p1,p2", [(4, 0), (4, 2), (3, 4), (5, 4), (2, 5)])
def test_pg_every_score_a_client_sends_is_taken(opened, p1, p2):
    """The leave at match point and the awarded 5-4 among them."""
    live._require_live_pg()
    ans, _changed_, games, held = live._run(_one(p1, p2))
    assert ans == (200, "active") and [g[1] for g in games] == [True] and held == [], (ans, games, held)


async def _told_again():
    async with live._case() as (_schema, sm):
        await _world(sm)
        same, other = _rep("ranked_ge10_120000_r3", 2, 1), _rep("ranked_ge10_130000_r3", 1, 2, a=P2, b=P1)
        return [await _send(sm, r) for r in (same, same, other, same)], await _held(sm)


def test_pg_the_same_report_again_is_kept_once(opened):
    live._require_live_pg()
    answers, held = live._run(_told_again())
    assert answers == [REFUSED] * 4
    assert held == [_row("ranked_ge10_120000_r3", "2-1"), _row("ranked_ge10_130000_r3", "1-2", P2)]


@pytest.mark.parametrize("word", ["failed", "quota", "deleted"])
def test_pg_a_report_that_nothing_holds_is_asked_for_again(opened, monkeypatch, word):
    live._require_live_pg()
    nothing_holds_it(monkeypatch, word)
    ans, changed, games, held = live._run(_one(2, 1))
    assert (ans, changed, games, held) == (NOT_KEPT, {}, [], []), (ans, changed, games, held)


@pytest.mark.parametrize("a,b,want", [
    (NEW, P2, (NOT_KEPT, set(), [])),
    (P1, NEW, (REFUSED, {"match_report_quarantine"}, [_row("ranked_none_120000_r3", "2-1", named=1)]))],
    ids=["the-reporter", "the-other"])
def test_pg_an_account_never_seen_before_is_not_made_and_not_named(opened, a, b, want):
    """The account that the report would have made goes with the rollback. (The room has the
    server's name and no record, so the report's own word makes the game ranked.)"""
    live._require_live_pg()
    ans, changed, games, held = live._run(_one(2, 1, a=a, b=b, room="ranked_none_120000_r%d"))
    assert (ans, set(changed), held) == want and games == [], (ans, changed, games, held)


async def _a_full_list(fn=None):
    """50 of P1's reports wait in the staff's list; then P1 and P2 send one each."""
    async with live._case() as (_schema, sm):
        ids = await _world(sm)
        await kinds._exec(sm, (
            "INSERT INTO match_report_quarantine (mode, reason, http_status, group_id, reporter_id, payload)"
            " SELECT '1v1', 'unfinished_game', 409, CAST(:p AS uuid), CAST(:p AS uuid),"
            "        jsonb_build_object('seed', n) FROM generate_series(1, 50) n"), p=str(ids[P1]))
        return (await _send(sm, _rep("ranked_ge10_120000_r3", 2, 1), fn),
                await _send(sm, _rep("ranked_ge10_130000_r3", 1, 2, a=P2, b=P1), fn))


def test_pg_the_limit_of_waiting_reports_counts_per_reporter(opened):
    live._require_live_pg()
    assert live._run(_a_full_list()) == (NOT_KEPT, REFUSED)


async def _casual_and_repeat():
    async with live._case() as (_schema, sm):
        ids = await _world(sm)
        await kinds._ranked_off(sm, ids[P2])            # so the server does not raise it to ranked
        casual = await _send(sm, _rep("qp_ge10_000001", 2, 1, False))
        async with sm() as db:
            await live._insert(db, "matches", {
                "player1_id": ids[P1], "player2_id": ids[P2], "winner_id": ids[P1],
                "p1_rounds_won": 2, "p2_rounds_won": 1, "is_ranked": True,
                "photon_room_id": "ranked_ge10_110000_r3", "reported_by": ids[P1]})
            await db.commit()
        again = await _send(sm, _rep("ranked_ge10_110000_r3", 2, 1))
        return casual, again, await kinds._games(sm), await _held(sm)


def test_pg_a_casual_game_and_a_game_on_record_answer_as_before(opened):
    live._require_live_pg()
    casual, again, games, held = live._run(_casual_and_repeat())
    assert casual[0] == 200 and again == (200, "duplicate") and held == [], (casual, again, held)
    assert [(g[0], g[1]) for g in games] == [("qp_ge10_000001", False), ("ranked_ge10_110000_r3", True)]


def test_accept_and_credit_never_take_one():
    row = {"mode": "1v1", "reason": main.REPORT_UNFINISHED}
    assert main._qapply_held_check(row, {"ok": True}) == "word"
    assert main._qapply_held_check({**row, "mode": "team"}, {"ok": True}) == "team"


# -- planted changes: each case above is red with one ---------------------------------------------------------

@pytest.mark.parametrize("floor,score,red", [
    (FLOOR.replace("< 4", "< 1"), (2, 1), 200),         # no floor: 2-1 is a ranked game again
    (FLOOR + " and report.p1_rounds_won + report.p2_rounds_won > 1", (1, 0), 200),      # all but a 1-0
    (FLOOR.replace("< 4", "< 5"), (4, 2), 409)])        # 2v2's floor: the leave score is lost
def test_pg_mutants_are_red(opened, floor, score, red):
    live._require_live_pg()
    fn = LF._mutant_route(main, "submit_match", FLOOR, floor)
    ans, _changed_, _games, _list = live._run(_one(*score, fn=fn))
    print("RED", floor, score, ans)
    assert ans[0] == red, ans


def test_pg_mutant_a_409_for_a_report_that_nothing_holds(opened, monkeypatch):
    live._require_live_pg()
    nothing_holds_it(monkeypatch, "failed")
    ans, changed, _games, held = live._run(_one(2, 1, fn=LF._mutant_route(main, "submit_match", HELD, "if False:")))
    assert (ans, changed, held) == (REFUSED, {}, []), (ans, changed, held)


def test_pg_mutant_a_list_without_a_limit(opened):
    live._require_live_pg()
    fn = LF._mutant_route(main, "submit_match", "group_id=_me", "group_id=None")
    assert live._run(_a_full_list(fn)) == (REFUSED, REFUSED)
