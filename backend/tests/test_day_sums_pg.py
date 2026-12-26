"""sitting.binomial_vs_own on a real PostgreSQL: the statement that makes each sum once per player answers what the one
that added up the player's other sittings for every sitting answered (day_sums_old_form.py), in every column, type and
null. Games, players and levels are MADE UP; they stand in a temporary table that covers `matches` in the case's
transaction."""

import math
import os
import random
import re
import sys
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import day_sums_old_form as old_sums  # noqa: E402
import review_measures as rm  # noqa: E402
from test_admin_cheat_page_db import live  # noqa: E402,F401  (the suite's own case and skip rule)

OP = "sitting.binomial_vs_own"
EDGES, WINDOW = [31, 47], 30
LOW, MID, HIGH = 10, 40, 90                                  # a ping in each of the three strata
TABLE = ("CREATE TEMP TABLE matches (id uuid, ended_at timestamptz, player1_id uuid, player2_id uuid, "
         "is_ranked boolean, invalidated_at timestamptz, p1_blocks_activated integer, p2_blocks_activated integer, "
         "p1_blocks_successful integer, p2_blocks_successful integer, p1_ping_avg smallint, p2_ping_avg smallint) "
         "ON COMMIT DROP")
COLS = ("id", "ended_at", "player1_id", "player2_id", "is_ranked", "invalidated_at", "p1_blocks_activated",
        "p2_blocks_activated", "p1_blocks_successful", "p2_blocks_successful", "p1_ping_avg", "p2_ping_avg")


class Games:
    """Made-up games. A game's day is so many days back, at noon UTC and a minute of its own, so no two games end at
    one time. A player's stratum is the OTHER seat's ping."""
    def __init__(self):
        self.rows = []
        self.noon = datetime.now(timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0)

    def add(self, a, b, back, a_blocks, b_blocks, a_ping, b_ping, ranked=True, void=False):
        at = self.noon - timedelta(days=back) + timedelta(seconds=len(self.rows))
        self.rows.append(dict(zip(COLS, (
            uuid.uuid4(), at, a, b, ranked, at if void else None, a_blocks[0], b_blocks[0], a_blocks[1], b_blocks[1],
            a_ping, b_ping))))


def _player(n):
    return uuid.UUID(int=n + 1)


def _named(g):
    """One player for each case that has to be there. `x` meets them all and is nobody's case."""
    p = {name: _player(100 + i) for i, name in enumerate(
        ("x", "y", "alone", "no_ping", "own_stratum", "tie", "two_a_day", "none_left_in_stratum"))}
    x, y = p["x"], p["y"]
    g.add(p["alone"], x, 2, (9, 4), (8, 3), LOW, LOW)                   # the only sitting there is
    for back in (2, 3):
        g.add(p["no_ping"], x, back, (9, back), (8, 3), LOW, None)      # no stratum is known
    g.add(p["own_stratum"], x, 2, (9, 4), (8, 3), LOW, HIGH)            # that day's stratum has no other sitting
    g.add(p["own_stratum"], x, 3, (9, 5), (8, 3), LOW, LOW)
    for back, pings in ((2, (HIGH, LOW)), (3, (LOW, LOW, HIGH)), (4, (MID, HIGH))):       # one, two, and one of each
        for ping in pings:
            g.add(p["tie"], x, back, (7, back), (8, 3), LOW, ping)
    for other, won in ((x, 1), (y, 6)):                                 # two sittings on one day, and one more
        g.add(p["two_a_day"], other, 2, (9, won), (8, 3), LOW, MID)
    g.add(x, p["two_a_day"], 5, (8, 3), (9, 2), MID, LOW)               # from the second seat
    for back in (2, 3):                                                 # zero of nine and nine of nine
        g.add(p["none_left_in_stratum"], y, back, (9, 9 * (back - 2)), (8, 8), LOW, MID)
    return p


def _any(g, seed):
    """Many games of a few players, with values that count for nothing among them."""
    rnd = random.Random(seed)
    for _n in range(500):
        a, b = rnd.sample(range(9), 2)

        def blocks():
            tried = rnd.choice((None, 0, 1, 2, 5, 9, 30, 400))
            return tried, rnd.choice((None, -1, 0, tried or 0, (tried or 0) // 2, (tried or 0) // 3, (tried or 0) + 1))
        g.add(_player(a), _player(b), rnd.randint(1, 12), blocks(), blocks(),
              rnd.choice((None, LOW, 31, MID, 47, HIGH)), rnd.choice((None, LOW, 31, MID, 47, HIGH)),
              ranked=rnd.random() > 0.05, void=rnd.random() < 0.05)


def _statement(**levels):
    args = dict({"trials": "side.blocks_activated", "successes": "side.blocks_successful",
                 "stratify": "side.opponent_ping_avg", "edges": EDGES, "strata_label": "ping", "filters": [],
                 "window_days": WINDOW, "min_games": 1, "min_trials": 1, "base_min": 9, "z": math.inf}, **levels)
    entry = rm.REGISTRY[OP]
    return entry.impl[0](args, lambda n, _k: rm.REGISTRY[n], "days_back"), \
        dict(rm.sitting_binds(entry, args), days_back=WINDOW)


async def _answer(db, sql, binds):
    used = set(re.findall(r"(?<!:):([a-z_]\w*)", sql))
    return [dict(r) for r in (await db.execute(text(sql), {k: v for k, v in binds.items() if k in used})).mappings()]


def _written(rows):
    """Each row as text, name, value and type of every column, in one order: the statement promises none."""
    return sorted(repr([(k, type(v).__name__, v) for k, v in r.items()]) for r in rows)


def _both(live, games, *levels):  # noqa: F811
    """For each set of levels: the rows before the level and the rows answered, by the old form and by the new."""
    async def go():
        out = []
        async with live.sm() as db:
            await db.execute(text(TABLE))
            await db.execute(text("INSERT INTO matches (%s) VALUES (%s)" % (
                ", ".join(COLS), ", ".join(":" + c for c in COLS))), games.rows)
            for lv in levels:
                sql, binds = _statement(**lv)
                old = old_sums.old_form(sql)
                out.append([await _answer(db, q, binds) for q in (
                    old_sums.base_of(old), old_sums.base_of(sql), old, sql)])
            await db.rollback()
        return out
    return live.run(go())


def test_the_cases_that_can_differ_answer_alike(live):  # noqa: F811
    g = Games()
    p = _named(g)
    ((old_base, new_base, old, new),) = _both(live, g, {})
    assert _written(new_base) == _written(old_base) and _written(new) == _written(old)
    by = {}
    for r in new_base:
        by.setdefault(r["v"], []).append(r)
    day = {name: {(g.noon.date() - r["d"]).days: r for r in by[who]} for name, who in p.items() if name != "two_a_day"}
    # controls: each case is there, with the values that a sum by hand gives
    (r,) = by[p["alone"]]
    assert (r["bk"], r["pb"], r["nb"], r["pa"], r["na"]) == (0, None, None, None, None)
    assert [(day["no_ping"][n]["bk"], day["no_ping"][n]["pb"], day["no_ping"][n]["nb"], day["no_ping"][n]["na"],
             day["no_ping"][n]["pa"]) for n in (2, 3)] == [(-1, None, None, 9, 3 / 9), (-1, None, None, 9, 2 / 9)]
    r = day["own_stratum"][2]
    assert (r["bk"], r["pb"], r["nb"], r["pa"], r["na"]) == (2, None, None, 5 / 9, 9)
    # the three cases in which a base is empty, BY NAME, as they are answered: stratum, p and its base
    answered = {(r["subject"], (g.noon.date() - r["d"]).days): (r["stratum"], r["p"], r["basis"]) for r in new}
    assert not [who for who, _day in answered if who == p["alone"]], "a sitting that is all of the player's games"
    for case, name, want in (
            ("a sitting whose usual stratum is -1, no ping: the player's other sittings", "no_ping", (-1, 3 / 9, "all")),
            ("a sitting that holds all of its stratum while other strata hold more: the second base", "own_stratum",
             (2, 5 / 9, "all"))):
        assert answered[p[name], 2] == want, case
    # ties of mode(): the lower stratum; in it stand one game of day 2, two of day 3; in the middle one of day 4
    tie = day["tie"]
    assert [tie[n]["bk"] for n in (2, 3, 4)] == [0, 0, 1]
    assert [(tie[n]["nb"], tie[n]["pb"]) for n in (2, 3, 4)] == [(14, 6 / 14), (7, 2 / 7), (None, None)]
    assert [tie[n]["na"] for n in (2, 3, 4)] == [35, 28, 35]
    two = {(r["o"], r["ss"]): (r["nb"], r["pb"]) for r in by[p["two_a_day"]] if (g.noon.date() - r["d"]).days == 2}
    assert two == {(p["x"], 1): (18, 8 / 18), (p["y"], 6): (18, 3 / 18)}
    assert {day["none_left_in_stratum"][n]["pb"] for n in (2, 3)} == {0.0, 1.0}
    assert not [r for r in new if r["subject"] == p["none_left_in_stratum"]]      # a base of all or none gives no z


@pytest.mark.parametrize("seed", (1, 2, 3))
def test_any_games_answer_alike_at_every_level(live, seed):  # noqa: F811
    g = Games()
    _any(g, seed)
    got = _both(live, g, {}, {"base_min": 0}, {"base_min": 1000}, {"z": -1.3}, {"min_games": 2, "min_trials": 6})
    for old_base, new_base, old, new in got:
        assert _written(new_base) == _written(old_base) and _written(new) == _written(old)
    base, answered = got[0][1], [len(new) for _ob, _nb, _o, new in got]
    # controls: the comparison had something to compare
    assert len(base) > 100 and {r["bk"] for r in base} == {-1, 0, 1, 2}
    assert {r["basis"] for r in got[0][3]} == {"ping", "all"}
    assert 0 < answered[3] < answered[0] and 0 < answered[4] < answered[0], answered
