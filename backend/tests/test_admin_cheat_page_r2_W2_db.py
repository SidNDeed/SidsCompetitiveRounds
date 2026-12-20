"""ORDER-R2 lane W2 against a real PostgreSQL 16: a sitting check's base and
games_fired are counted inside the rule's own POPULATION, its filters
included (finding 29 of codex-r2/r2.out, the part lane W left open).

The set-up is lane C's (test_admin_cheat_page_fix_c.py), imported whole, as
lane W's file does: SEAT_EVIDENCE_TEST_PG_DSN with its opt-out (live cases
FAIL rather than skip unless SEAT_EVIDENCE_TEST_PG_OPTOUT=1), each read called
as the tab's door calls it (cheat_page_direct), `loaded_rules` patched to a
made-up rule set.
Rules and ids are MADE UP.
"""

import contextlib
import os
import sys
import uuid
from datetime import timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp  # noqa: E402,F401
import review_measures as rm  # noqa: E402
import test_admin_cheat_page_fix_c as fc  # noqa: E402
from test_admin_cheat_page_fix_c import (  # noqa: E402,F401  (live: the module fixture)
    REV, Seed, _docs, _get, live)

_RATE = rm.Entry("sitting", "sitting.rate_vs_own", args=(("num", "side"), ("den", "side")))
R_CTRL, R_CS, R_RP = "r0w2c0000", "r0w2c0001", "r0w2c0002"


def _rule(rid, filters):
    # a loaded rate_vs_own rule always carries `filters` and window_days (review_rules)
    return fc._Rule(id=rid, scope="sitting", show=[("r", "rate"), ("o", "own_rate")],
                    sitting=(_RATE, {"num": "side.shots_hit", "den": "side.shots_fired",
                                     "filters": list(filters), "window_days": 30}, {}))


RULES = {R_CTRL: _rule(R_CTRL, []),
         R_CS: _rule(R_CS, ["pop.completed_series"]),
         R_RP: _rule(R_RP, ["pop.reporter_is_player"])}


def _rs(rid):
    class _OneRS(fc._RS):
        rules = fc.RULES + [RULES[rid]]
    return _OneRS()


@contextlib.contextmanager
def _rules(live, rs):
    saved = live.state["rules"]
    live.state["rules"] = ("loaded", rs, None)
    try:
        yield
    finally:
        live.state["rules"] = saved


def _series(s, status, invalid=False, completed_at=None):
    import test_title_ladder_hooks_live as lh

    async def go():
        async with s.live.sm() as db:
            sid = uuid.uuid4()
            row = {"id": sid, "player1_id": s.lo, "player2_id": s.hi, "status": status, "created_at": s.now}
            if completed_at is not None:
                # a completed series records when it completed (ru U2 reads it)
                row["completed_at"] = completed_at
            if invalid:
                # only when meant: _insert writes NOW() for a value given as None
                row["invalidated_at"] = s.now
            await lh._insert(db, "ranked_series", row)
            await db.commit()
            return str(sid)
    return s.live.run(go())


# rv (the judged base): test_r2_29_w2_a_sitting_checks_base_and_games_fired_stay_inside_its_population_filters is retired; it applied the population filters to today's match row over the pass-wide base; a sitting check's receipts hold only the games its own filters admitted when it ran (test_sitting_receipts_rv_sv_db.py: the reporter filter)
