"""Round rt, lane SV against a real PostgreSQL 16: the sitting base, stored
integers at every conversion limit, the order of a player's flags, and the
added counts in and outside the judged base (admin_cheat_page.py).

The set-up is lane C's (test_admin_cheat_page_fix_c.py), imported whole. Each
test named test_rt_<n>_... is the proof of the finding on line <n> of
codex-rt/rt.out. Rules, ids and levels are MADE UP; steam ids are synthetic
16-digit ids.
"""

import os
import sys
from datetime import timedelta

import pytest
from sqlalchemy import text

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp  # noqa: E402
import cheat_page_direct  # noqa: E402
import test_admin_cheat_page_fix_c as fc  # noqa: E402
from test_admin_cheat_page_fix_c import (  # noqa: E402,F401  (live: the module fixture)
    R_COMBAT, R_NOTE, R_SIT, REV, S_ADMIN, Seed, _cheat_of, _docs, _get, live)


def _cursor(s):
    s._do("INSERT INTO review_cursor (name, rules_rev) VALUES ('sittings', :r)", {"r": REV})


def _taken_in(s, mid, at):
    """The sitting pass took the game in at `at` (review_seen.seen_at)."""
    s._do("INSERT INTO review_seen (match_id, created_at, seen_at) VALUES (:m, :t, :t)", {"m": mid, "t": at})


# -- T9: a game is in a sitting check's base only when a pass that examined it has run ------------------------

def _sit(live):
    ch = _get(live, "cheats")
    d = _docs(ch)[R_SIT]
    assert ch["games_judged_sitting"] == d["games_judged_this_rule_set"]
    return d["games_judged_this_rule_set"], d["games_fired"]


def test_rt_9_the_end_lag_passing_puts_no_game_in_the_sitting_base(live):
    s = Seed(live)
    noon = (s.now - timedelta(days=1)).replace(hour=12, minute=0, second=0)
    g = s.match(ended=noon)
    _cursor(s)
    # the pass that took g in ran one second after its end: every sitting statement left it out then, and no
    # pass over its sitting has run since, however long ago that is now
    _taken_in(s, g, noon + timedelta(seconds=1))
    s.sitting(g, True, noon.date())
    assert _sit(live) == (0, 0)
    # no proof either: a later pass over another pair's sitting, or over this pair's sitting of another day
    other = s.match(p1=s.lo, p2=live.ids["c"], ended=noon + timedelta(minutes=20))
    _taken_in(s, other, noon + timedelta(minutes=40))
    before = s.match(ended=noon - timedelta(days=1))
    _taken_in(s, before, noon + timedelta(minutes=40))
    assert _sit(live) == (2, 0)
    # a later game of the pair's same day, taken in too early for g as well: nothing new is proved
    early = s.match(p1=s.hi, p2=s.lo, ended=noon + timedelta(seconds=30))
    _taken_in(s, early, noon + timedelta(seconds=90))
    assert _sit(live) == (2, 0)
    # control: one taken in past g's lag proves a pass that held g (and `early`, and itself)
    late = s.match(p1=s.hi, p2=s.lo, ended=noon + timedelta(minutes=10))
    _taken_in(s, late, noon + timedelta(minutes=13))
    assert _sit(live) == (5, 1)
    # control: while that sitting waits again, none of its three games is in the base
    s._do("INSERT INTO review_sitting_dirty (pair_lo, pair_hi, day) VALUES (:lo, :hi, :d)",
          {"lo": s.lo, "hi": s.hi, "d": noon.date()})
    assert _sit(live) == (2, 0)


def test_rt_9_a_game_taken_in_at_its_lag_is_in_the_base_control(live):
    s = Seed(live)
    _cursor(s)
    lag = cp.sitting_lag_s()
    for at, n in ((lag - 1, 0), (lag, 1)):
        g = s.match(ended=s.ended)
        _taken_in(s, g, s.ended + timedelta(seconds=at))
        assert _sit(live)[0] == n, at
        s._do("DELETE FROM review_seen", {})

