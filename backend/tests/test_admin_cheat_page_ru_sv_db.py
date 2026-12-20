"""Round ru, lane SV3 against a real PostgreSQL 16: the sitting base (U1, U2,
U8) and the full view's records read alone (U3, U11).

The set-up is lane C's (test_admin_cheat_page_fix_c.py) and round rt's
(test_admin_cheat_page_rt_sv_db.py, test_admin_cheat_page_rt_sv_g_db.py),
imported whole. Each test named test_ru_<n>_... is the proof of finding U<n>
(line n + 1 of codex-ru/ru.out). Rules, ids and levels are MADE UP; steam ids
are synthetic 16-digit ids.
"""

import os
import sys
import types
from datetime import timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import seat_evidence as se  # noqa: E402
import test_admin_cheat_page_fix_c as fc  # noqa: E402
from test_admin_cheat_page_fix_c import (  # noqa: E402,F401  (live: the module fixture)
    R_SIT, REV, Seed, _get, live)
from test_admin_cheat_page_rt_sv_db import _cursor, _sit, _taken_in  # noqa: E402

SIT_RULE = next(r for r in fc.RULES if r.id == R_SIT)


class _PassRS:
    """The sitting pass's rule set: the loaded revision, one sitting rule whose
    statement reads nothing (so it fires on nothing)."""
    rev = REV

    def __init__(self, rules):
        self.sitting_rules = rules

    def horizon_days(self):
        return 30

    def sitting_statement(self, rule):
        return "SELECT 1 AS x WHERE CAST(:snap AS timestamptz) IS NULL", {}

    def sitting_items(self, rule, rows):
        return []


def _pass(live, s):
    """One real seat_evidence.sitting_pass over the test database."""
    s._do("INSERT INTO runtime_settings (key, value) VALUES ('seat_evidence_worker', '1') "
          "ON CONFLICT (key) DO UPDATE SET value = '1'", {})
    try:
        got = live.run(se.sitting_pass(live.sm, types.SimpleNamespace(ruleset=_PassRS([SIT_RULE]))))
    finally:
        s._do("DELETE FROM runtime_settings WHERE key = 'seat_evidence_worker'", {})
    assert got.get("rule_errors") == 0 and "off" not in got, got
    return got


def _old(s, mid, at):
    """The match row as committed at `at` (the pass reads rows created a lag ago)."""
    s._do("UPDATE matches SET created_at = :t WHERE id = CAST(:m AS uuid)", {"t": at, "m": mid})


def _noon(s):
    return (s.now - timedelta(days=1)).replace(hour=12, minute=0, second=0)


# -- U1: a game the pass examined in its final state is in the base ------------------------------------------

def test_ru_1_a_game_marked_before_its_lag_is_in_the_base_once_a_pass_has_judged_it(live):
    s = Seed(live)
    noon = _noon(s)
    g = s.match(ended=noon)
    _old(s, g, noon)
    _cursor(s)
    # the game was taken in 119 s after its end, its sitting waits: a pass has not judged it
    _taken_in(s, g, noon + timedelta(seconds=se.READY_LAG_S - 1))
    s._do("INSERT INTO review_sitting_dirty (pair_lo, pair_hi, day) VALUES (:lo, :hi, :d)",
          {"lo": s.lo, "hi": s.hi, "d": noon.date()})
    assert _sit(live) == (0, 0)
    got = _pass(live, s)
    assert got["evaluated"] == 1, got
    # the pass's rules read the game (ended a day ago): it is in the base, and the sitting is cleared
    assert _sit(live) == (1, 0)
    assert s._do("SELECT count(*) FROM review_sitting_dirty", {}) == 0


def test_ru_1_a_pass_that_has_not_run_judges_nothing_control(live):
    s = Seed(live)
    noon = _noon(s)
    g = s.match(ended=noon)
    _old(s, g, noon)
    _cursor(s)
    _taken_in(s, g, noon + timedelta(seconds=se.READY_LAG_S - 1))
    s._do("INSERT INTO review_sitting_dirty (pair_lo, pair_hi, day) VALUES (:lo, :hi, :d)",
          {"lo": s.lo, "hi": s.hi, "d": noon.date()})
    s._do("DELETE FROM review_sitting_dirty", {})          # cleared by no pass: its game is still not stamped
    assert _sit(live) == (0, 0)


# -- U2: a game of a series that had not completed when the pass ran is not in the base --------------------

def _series(live, s):
    import test_title_ladder_hooks_live as lh

    async def go():
        async with live.sm() as db:
            row = await lh._insert(db, "ranked_series", {"player1_id": s.lo, "player2_id": s.hi,
                                                         "status": "active"})
            await db.commit()
            return str(row["id"])
    return live.run(go())


def test_ru_2_a_game_judged_before_its_series_completed_is_not_in_the_base(live):
    s = Seed(live)
    noon = _noon(s)
    _cursor(s)
    sid = _series(live, s)
    g = s.match(ended=noon)
    _old(s, g, noon)
    s._do("UPDATE matches SET series_id = CAST(:r AS uuid) WHERE id = CAST(:m AS uuid)", {"r": sid, "m": g})
    got = _pass(live, s)                                   # marks the sitting and runs over it: series open
    assert (got["marked_rows"], got["evaluated"]) == (1, 1), got
    assert _sit(live) == (0, 0)
    # the series completes after that pass: the pass's rules never read it complete
    s._do("UPDATE ranked_series SET status = 'completed', completed_at = clock_timestamp() "
          "WHERE id = CAST(:r AS uuid)", {"r": sid})
    assert _sit(live) == (0, 0)
    # control: the series' next game re-marks the sitting; the pass that runs over it now reads the series
    # complete, and both games are in the base
    g2 = s.match(ended=noon + timedelta(minutes=10))
    _old(s, g2, noon + timedelta(minutes=10))
    s._do("UPDATE matches SET series_id = CAST(:r AS uuid) WHERE id = CAST(:m AS uuid)", {"r": sid, "m": g2})
    _pass(live, s)
    assert _sit(live) == (2, 0)


def test_ru_2_a_game_of_no_series_is_in_the_base_after_one_pass_control(live):
    s = Seed(live)
    noon = _noon(s)
    _cursor(s)
    g = s.match(ended=noon)
    _old(s, g, noon)
    _pass(live, s)
    assert _sit(live) == (1, 0)


# -- U8: a game a note sitting check examined is judged by the loaded set -----------------------------------

def test_ru_8_a_note_sitting_check_alone_judges_its_games(live):
    note = fc._Rule(id=R_SIT, scope="sitting", effect="note", sitting=SIT_RULE.sitting, show=SIT_RULE.show)

    class _NoteOnly(fc._RS):
        rules = [note]
    s = Seed(live)
    g = s.match()
    _cursor(s)
    _taken_in(s, g, s.now)
    saved = live.state["rules"]
    try:
        live.state["rules"] = ("loaded", _NoteOnly(), None)
        assert sum(d["games_judged_all"] for d in _get(live, "overview")["days"]) == 1
        assert _get(live, "cheats", days="30")["games_judged_all"] == 1
        assert _get(live, "player", id=live.ids["slo"], days="30")["games_judged_all"] == 1
        # control: no pass has taken the game in, nothing judges it
        s._do("DELETE FROM review_seen", {})
        assert _get(live, "cheats", days="30")["games_judged_all"] == 0
    finally:
        live.state["rules"] = saved

