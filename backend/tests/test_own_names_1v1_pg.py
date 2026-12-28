"""OWN-NAMES 2: a 1v1 report names its reporter only.

One client reports both players of a game. The reporter's own name is their
word; the other name is what the reporter's client holds of the opponent. It
names a new row and a row that has no name yet; a name already there stays,
and so does last_seen. Red before: the report wrote both.

own_names_pg.py says on what the cases run.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import own_names_pg as own  # noqa: E402
from own_names_pg import live, main  # noqa: E402
from shop_pg import remade  # noqa: E402
from test_title_ladder_hooks_live import opened  # noqa: E402,F401  (fixture)

A, B, C = live.P1, live.P2, live.P3
NEW = "76561190000000461"               # an invented id that no players row holds
ONE = ", told_by_another=report.player1.steam_id != report.reported_by_steam_id)"
TWO = ", told_by_another=report.player2.steam_id != report.reported_by_steam_id)"


def report(room, a, b, a_name, b_name, by):
    """A casual 1v1 of a (first seat) and b, reported by `by`."""
    r = live._report_1v1(room, a=a, b=b, ranked=False)
    r.player1.display_name, r.player2.display_name, r.reported_by_steam_id = a_name, b_name, by
    return r


async def the_names(sm, fn):
    a0, b0 = await own.row(sm, A), await own.row(sm, B)
    got = await own.recorded(sm, fn, report("qp_own_000001_r7", A, B, "A by themselves", "A name for B", A))
    assert got.winner_steam_id == A, ("the result", got)
    assert await own.row(sm, B) == b0, ("the second seat keeps name and time", await own.row(sm, B), b0)
    a1 = await own.row(sm, A)
    assert a1[0] == "A by themselves" and a1[1] > a0[1], ("the reporter names themselves", a1)
    # the same pair, reported from the second seat
    await own.recorded(sm, fn, report("qp_own_000002_r7", A, B, "A name for A", "B by themselves", B))
    assert await own.row(sm, A) == a1, ("the first seat keeps name and time", await own.row(sm, A), a1)
    b1 = await own.row(sm, B)
    assert b1[0] == "B by themselves" and b1[1] > b0[1], ("the reporter names themselves", b1)


async def no_name_yet(sm, fn):
    """A first game against a player this server never saw, and a row that holds its id."""
    await own.recorded(sm, fn, report("qp_own_000003_r7", A, NEW, "A", "New one", A))
    assert (await own.row(sm, NEW))[0] == "New one", ("a new row is named", await own.row(sm, NEW))
    await own.recorded(sm, fn, report("qp_own_000004_r7", A, NEW, "A", "Another word", A))
    assert (await own.row(sm, NEW))[0] == "New one", ("the first name stays", await own.row(sm, NEW))
    await own.unnamed(sm, C)
    await own.recorded(sm, fn, report("qp_own_000005_r7", A, C, "A", "Healed", A))
    assert (await own.row(sm, C))[0] == "Healed", ("a row without a name is named", await own.row(sm, C))


def test_a_report_names_its_reporter_only(opened):  # noqa: F811
    async def body(sm, _ids):
        await the_names(sm, main.submit_match)
        await no_name_yet(sm, main.submit_match)
    own.played(body)


def test_mutant_the_name_of_the_second_seat_counts(opened):  # noqa: F811
    async def body(sm, _ids):
        await the_names(sm, remade("submit_match", (TWO, ")")))
    own.red_at(body, "the second seat keeps name and time")


def test_mutant_the_name_of_the_first_seat_counts(opened):  # noqa: F811
    async def body(sm, _ids):
        await the_names(sm, remade("submit_match", (ONE, ")")))
    own.red_at(body, "the first seat keeps name and time")


def test_mutant_the_reporter_counts_as_another(opened):  # noqa: F811
    async def body(sm, _ids):
        await the_names(sm, remade("submit_match", (ONE, ", told_by_another=True)")))
    own.red_at(body, "the reporter names themselves")
