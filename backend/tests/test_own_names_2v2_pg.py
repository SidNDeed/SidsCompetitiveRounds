"""OWN-NAMES 3: a 2v2 report names its reporter only.

One client reports all four players. The reporter's own name is their word;
the three others are what that client holds. A row without a name is named, a
name already there stays, and so does last_seen. Red before: all four rows
were written. A new row cannot come from this report: its players must be the
series' own four.

own_names_pg.py says on what the cases run. The report window settles a stored
report through the same body with the same reporter; it is not run here.
"""

import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import own_names_pg as own  # noqa: E402
from own_names_pg import live, main  # noqa: E402
from shop_pg import remade  # noqa: E402
from test_title_ladder_hooks_live import opened  # noqa: E402,F401  (fixture)

FOUR = (live.P1, live.P2, live.P3, live.P4)
SEATS = ("t1a", "t1b", "t2a", "t2b")
ROOM = "team_ownnames"


def report(sid, game, names, by):
    """Game `game` of the series, the four in their stored seats, reported by `by`."""
    r = live._report_2v2(sid, "%s_0%d0000_r6" % (ROOM, game), FOUR)
    for seat, name in zip(SEATS, names):
        getattr(r, seat).display_name = name
    r.reported_by_steam_id = by
    return r


async def one_report(sm, ids, by, game=1, sid=None):
    """The four rows before, the report of FOUR[by] with a wrong name for everybody else, the rows after."""
    sid = sid or await live._team_series(sm, ids, ROOM, FOUR)
    was = [await own.row(sm, s) for s in FOUR]
    names = ["By themselves %d" % by if i == by else "Told %d" % i for i in range(4)]
    await own.recorded(sm, main.submit_team_match, report(sid, game, names, FOUR[by]))
    now = [await own.row(sm, s) for s in FOUR]
    for i in range(4):
        if i != by:
            assert now[i] == was[i], ("seat %s keeps name and time" % SEATS[i], now[i], was[i])
    assert now[by][0] == names[by] and now[by][1] > was[by][1], ("the reporter names themselves", now[by])
    return sid


def test_a_report_names_its_reporter_only(opened):  # noqa: F811
    async def body(sm, ids):
        sid = await one_report(sm, ids, 0)
        await own.unnamed(sm, FOUR[1])
        await own.recorded(sm, main.submit_team_match,
                           report(sid, 2, ("One", "Healed", "Told", "Three by themselves"), FOUR[3]))
        got = [(await own.row(sm, s))[0] for s in FOUR]
        assert got[1] == "Healed", ("a row without a name is named", got)
        assert got[0] == "By themselves 0" and got[3] == "Three by themselves", ("their own word", got)
    own.played(body)


@pytest.mark.parametrize("seat", [0, 1, 2, 3])
def test_mutant_the_told_name_of_one_seat_counts(opened, monkeypatch, seat):  # noqa: F811
    name = SEATS[seat]

    async def body(sm, ids):
        monkeypatch.setattr(main, "_settle_team_report", remade("_settle_team_report", (
            ", told_by_another=report.%s.steam_id != _me)" % name, ")")))
        await one_report(sm, ids, (seat + 1) % 4)
    own.red_at(body, "seat %s keeps name and time" % name)


def test_mutant_the_reporter_counts_as_another(opened, monkeypatch):  # noqa: F811
    async def body(sm, ids):
        monkeypatch.setattr(main, "_settle_team_report", remade("_settle_team_report", (
            ", told_by_another=report.t2a.steam_id != _me)", ", told_by_another=True)")))
        await one_report(sm, ids, 2)
    own.red_at(body, "the reporter names themselves")
