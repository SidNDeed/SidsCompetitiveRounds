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

# rv (the judged base): test_ru_1_a_game_marked_before_its_lag_is_in_the_base_once_a_pass_has_judged_it is retired; it tested review_seen.seen_at stamps through a rule set with no bound statement; receipts are proved in test_sitting_receipts_rv_sv_db.py and test_sitting_receipts_tab_rv_sv_db.py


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


# rv (the judged base): test_ru_2_a_game_judged_before_its_series_completed_is_not_in_the_base is retired; it tested review_seen.seen_at stamps through a rule set with no bound statement; receipts are proved in test_sitting_receipts_rv_sv_db.py and test_sitting_receipts_tab_rv_sv_db.py


# rv (the judged base): test_ru_2_a_game_of_no_series_is_in_the_base_after_one_pass_control is retired; it tested review_seen.seen_at stamps through a rule set with no bound statement; receipts are proved in test_sitting_receipts_rv_sv_db.py and test_sitting_receipts_tab_rv_sv_db.py


# -- U8: a game a note sitting check examined is judged by the loaded set -----------------------------------

# rv (the judged base): test_ru_8_a_note_sitting_check_alone_judges_its_games is retired; it tested review_seen.seen_at stamps through a rule set with no bound statement; receipts are proved in test_sitting_receipts_rv_sv_db.py and test_sitting_receipts_tab_rv_sv_db.py

