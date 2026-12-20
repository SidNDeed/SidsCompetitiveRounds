"""Round rv, lane SV4, item 1 (the judged base) against a real PostgreSQL 16, the cheat page's side: a
sitting check's judged games are its own receipts (review_judged) under the loaded revision, inside the
window. The receipts are written by the real sitting pass over the public test kit's real sitting rule
(review_testkit ID_STEP) on the cheat page's database (round rt's set-up). Steam ids are synthetic; every
value is MADE UP."""
import os
import sys
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp  # noqa: E402
import review_testkit as tk  # noqa: E402
from test_admin_cheat_page_rt_sv_g_db import live  # noqa: E402,F401  (the cheat page's database)
from test_seat_evidence_live import CU, _drain, _players, _set, _step_sitting, revs  # noqa: E402,F401
from test_admin_cheat_page_r2_G_db import Seed  # noqa: E402
from test_sitting_receipts_rv_sv_db import _day_games  # noqa: E402


# -- the tab: a sitting check's judged games are its own receipts ---------------------------------------------------

def test_rv_item1_the_tab_counts_a_sitting_checks_own_receipts(live, revs):
    rs = revs.shadow.ruleset
    rules_by_id = {r.id: r for r in rs.rules}
    s = Seed(live)                               # a clean cheat page database (its own tables)
    extra = s.match()                            # no duration: the step rule does not admit it (no receipt here)

    async def go():
        sm = live.sm
        await _set(sm, "seat_evidence_worker", "1")
        ids = await _players(sm, *CU[:2])
        await _step_sitting(sm, ids, CU[0], CU[1], 1, "rt")
        await _drain(sm, revs.shadow)
        games = await _day_games(sm, ids[CU[0]], ids[CU[1]])
        now = datetime.now(timezone.utc)
        binds = {"since": now - timedelta(days=30), "now": now, "rev": rs.rev, "cursor": cp.SITTING_CURSOR,
                 "srids": cp.sitting_rule_ids(rules_by_id)}
        async with sm() as db:
            judged = {r["lane"]: r for r in (await db.execute(text(cp.JUDGED_SQL), binds)).mappings().all()}
            stats = (await db.execute(text(cp.RULE_STATS_SQL), dict(
                cp.base_binds(rules_by_id), since=binds["since"], now=now, rev=rs.rev))).mappings().all()
            # a receipt of another revision, on a game with none of the loaded one, counts nothing
            await db.execute(text("INSERT INTO review_judged (rules_rev, rule_id, match_id) "
                                  "VALUES ('rv0other0rev0', CAST(:r AS varchar), CAST(:m AS uuid))"), {"r": tk.ID_STEP, "m": extra})
            await db.commit()
            again = {r["lane"]: r for r in (await db.execute(text(cp.JUDGED_SQL), binds)).mappings().all()}
        return games, judged, stats, again
    games, judged, stats, again = live.run(go())
    assert judged["sitting"]["n"] == len(games), judged["sitting"]
    rows = {(r["kind"], r["k"]): r for r in stats}
    assert rows[("judged", tk.ID_STEP)]["n"] == len(games), rows.get(("judged", tk.ID_STEP))
    assert again["sitting"]["n"] == len(games)


