"""A series that the deletion of an account ended, and the staff's reversal of it.

An account that deletes itself with a 1v1 series open leaves that series to the server's pass: the
one who stays wins it when they led, with gold, rating and bets; every other standing is
`abandoned` / `member_deleted`, and the bets go back. A reversal takes the first kind back once and
answers "already_invalidated" on the second. A 2v2 series ended that way waits for staff
(`dc_incomplete`); there is nothing to take back, and the answer is "noop".

Against a real PostgreSQL, through the routes' own functions (LADDER_TEST_PG_DSN; without it these
fail, they do not skip): the world of test_delete_ends_pg.py, the staff's press of test_reversals_pg.py.
"""
import asyncio

import pytest

import main  # noqa: E402
import test_delete_ends_pg as ends  # noqa: E402
import test_report_room_kind_pg as rooms  # noqa: E402
import test_reversals_pg as rev  # noqa: E402
import test_title_ladder_hooks_live as live  # noqa: E402
from test_delete_ends_pg import BETTOR, P1, P2, armed  # noqa: E402,F401  (a fixture)
from test_match_duplicate_report_pg import _changed, _tables  # noqa: E402
from test_reversals_pg import admin_open  # noqa: E402,F401  (a fixture)
from test_title_ladder_hooks_live import opened  # noqa: E402,F401  (a fixture)


async def _seen(sm, ids):
    """What the series may move: rating, gold and XP of the two, and of the bettor what came in, what
    the stakes take, and how the bet ended."""
    two = [(float(r[0]), r[2], r[3]) for r in [await ends.purse(sm, ids[p]) for p in (P1, P2)]]
    return two, (await rooms._rows(sm, "SELECT p.gold_earned, p.gold_spent, b.settlement_kind FROM players p"
                                       " JOIN bets b ON b.player_id = p.id WHERE p.id = :p", p=ids[BETTOR]))[0]


async def _left_open(sm, wins):
    """P1 against P2 at `wins`, a bet of 10 on P1; then P2 deletes the account."""
    ids = await rooms._players(sm)
    sid = await ends._open_series(sm, ids, P1, P2, wins)
    await ends._with_a_bet_and_a_lease(sm, ids, sid, P1, P1)
    await ends.gone(sm, P2)
    return ids, sid, await _seen(sm, ids)


def _back(before, after):
    """Everybody stands where they stood before the series ended; the bet reads as given back. A stored
    rating change has one decimal."""
    (two, bettor), (two_after, bettor_after) = before, after
    for was, now in zip(two, two_after):
        assert abs(was[0] - now[0]) <= 0.051 and was[1:] == now[1:], (before, after)
    assert bettor[:2] == (100, 10) and bettor_after == (100, 0, "refunded"), (before, after)


def _won_and_taken_back():
    async def _go():
        async with live._case() as (_schema, sm):
            ids, sid, before = await _left_open(sm, (1, 0))
            await ends._pass(sm)
            won, paid = await ends._stand(sm, sid), await _seen(sm, ids)
            got = await asyncio.wait_for(asyncio.gather(*[rev._reverse(sm, sid, reason="press %d" % k) for k in range(4)]), 60)
            nobody = await rooms._rows(sm, "SELECT count(*) FROM players WHERE steam_id = :n", n=ends.NAMELESS)
            net = await rooms._rows(sm, "SELECT COALESCE(SUM(amount), 0) FROM gold_transactions WHERE reference_id = :s"
                                        " AND player_id = ANY(:two)", s=str(sid), two=[ids[P1], ids[P2]])
            return ids, before, won, paid, sorted(g["status"] for g in got), await _seen(sm, ids), nobody, net
    ids, before, won, paid, answers, after, nobody, net = live._run(_go())
    assert won == ("completed", ids[P1], None, True), won
    assert paid[0][0][0] > before[0][0][0] and paid[0][1][0] < before[0][1][0], ("both ratings moved", before, paid)
    assert paid[0][0][1] > before[0][0][1] and paid[1][0] > 100 and paid[1][2] == "won", ("gold came in", before, paid)
    assert answers == ["already_invalidated"] * 3 + ["reversed"], answers
    _back(before, after)
    assert nobody == [(0,)] and net == [(0,)], (nobody, net)


def test_pg_a_series_won_by_a_deletion_is_taken_back_once(armed, admin_open):
    """P1 led when P2 deleted the account, and wins. Four presses at once: one takes back both ratings, the
    winner's gold with the tax, the bettor's payout, and returns the stake; three take nothing."""
    _won_and_taken_back()


def test_pg_a_reversal_mutant_that_keeps_the_stakes_is_red(armed, admin_open, monkeypatch):
    async def _keeps(_db, _sid, team=False):
        return {"returned": 0, "without_kind": []}
    monkeypatch.setattr(main, "_return_settled_stakes", _keeps)
    with pytest.raises(AssertionError, match=r"100, 10, 'won'"):
        _won_and_taken_back()


def _undecided(wins):
    async def _go():
        async with live._case() as (schema, sm):
            ids, sid, before = await _left_open(sm, wins)
            await ends._pass(sm)
            ended, held = await ends._stand(sm, sid), await _tables(schema)
            answer = await rev._reverse(sm, sid)
            return ended, answer, _changed(held, await _tables(schema)), before, await _seen(sm, ids)
    ended, answer, moved, before, after = live._run(_go())
    assert ended == ends.ABANDONED, ended
    assert answer == {"status": "already_invalidated"} and moved == {}, (answer, moved)
    _back(before, after)


@pytest.mark.parametrize("wins", ((0, 0), (0, 1), (1, 1)), ids=("no_game", "the_deleted_account_led", "one_each"))
def test_pg_a_series_a_deletion_left_undecided_is_not_reversed(armed, admin_open, wins):
    """Its bet went back when it ended. A press answers so, and not one row of any table moves."""
    _undecided(wins)


def test_pg_a_reversal_mutant_that_goes_on_for_the_deletions_word_is_red(armed, admin_open, monkeypatch):
    monkeypatch.setattr(main, "_VOID_BY_CHECK_REASON", "member_deleted")
    with pytest.raises(AssertionError, match="reversed"):
        _undecided((1, 1))


@pytest.mark.parametrize("order", ("the_press_first", "the_pass_first", "both_at_once"))
def test_pg_the_deletions_pass_and_a_press_on_one_series(armed, admin_open, order):
    """P1 leads, P2 is gone, the series still stands open. Whoever comes first: at the end the series is
    void by the staff's word, every purse is where it was, and the bet went back once."""
    async def _go():
        async with live._case() as (_schema, sm):
            ids, sid, before = await _left_open(sm, (1, 0))
            if order == "both_at_once":
                _lines, answer = await asyncio.wait_for(asyncio.gather(ends._pass(sm), rev._reverse(sm, sid)), 60)
            else:
                if order == "the_pass_first":
                    await ends._pass(sm)
                answer = await rev._reverse(sm, sid)
            for _ in range(2):
                await ends._pass(sm)
            return (before, answer["status"], await _seen(sm, ids),
                    await rooms._rows(sm, "SELECT invalidation_reason, invalidated_at IS NOT NULL FROM ranked_series"
                                          " WHERE id = :s", s=sid), await ends._leases(sm, sid))
    before, answer, after, row, leases = live._run(_go())
    assert answer == "reversed" and row == [("a test reversal", True)] and leases == 0, (answer, row, leases)
    _back(before, after)


def test_pg_a_2v2_series_a_deletion_ended_waits_for_staff_and_is_not_reversed(armed, admin_open):
    async def _go():
        async with live._case() as (schema, sm):
            ids = await rooms._players(sm)
            sid = await ends._team(sm, ids)
            await ends.gone(sm, P2)
            row, held = await ends._team_row(sm, sid), await _tables(schema)
            answer = await rev._reverse_team(sm, sid)
            return row, answer, _changed(held, await _tables(schema))
    row, answer, moved = live._run(_go())
    assert row[0] == "dc_incomplete" and row[3] == "dc_manual_pending", row
    assert answer["status"] == "noop" and moved == {}, (answer, moved)
