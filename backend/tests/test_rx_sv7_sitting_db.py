"""Round rx, lane SV7, against a real PostgreSQL 16: the sitting judging under the one authority (P3) and rx
lines 26-29, 39, 40 and 44. The rules are the public test kit's sitting rule (review_testkit ID_STEP) under the
module's built revisions (test_seat_evidence_live's `revs`, plus one built here with no sitting rule), over
real match rows. The rule root's `current` pointer names the active revision where a test needs two. Each
test named test_rx_<n>_... is the proof of rx.out physical line n. Steam ids are synthetic; every value is
MADE UP.
"""
import json
import os
import sys

from sqlalchemy import text

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import pytest  # noqa: E402

import review_rules as rr  # noqa: E402
import review_testkit as tk  # noqa: E402
import seat_evidence as se  # noqa: E402
from test_seat_evidence_live import (  # noqa: E402,F401  (live, revs: the module's fixtures)
    CU, _drain, _match, _players, _rows, _scalar, _set, _step_sitting, live, revs)
from test_sitting_receipts_rv_sv_db import _day_games, _receipts  # noqa: E402
from test_sitting_receipts_rw_sv_db import _exec, _fresh, _point  # noqa: E402


@pytest.fixture(scope="module")
def nosit(revs):
    """A revision with the sitting rules removed, built into the module's store."""
    doc = tk.synthetic_doc()
    doc["rules"] = [r for r in doc["rules"] if r.get("scope") != "sitting"]
    _store, rev = tk.build_revision(os.path.dirname(revs.store), doc, name="nosit")
    rs = rr.load_dir(os.path.join(revs.store, "rules-" + rev))
    assert not rs.sitting_rules
    return rr.State(rs.rev, rs)


async def _findings(sm, rev=None):
    return {r["dedup_key"] for r in await _rows(
        sm, "SELECT dedup_key FROM seat_evidence_findings WHERE scope = 'sitting' AND rule_id = :r "
            "AND (CAST(:v AS varchar) IS NULL OR rules_rev = CAST(:v AS varchar))", r=tk.ID_STEP, v=rev)}


async def _requeue(sm):
    """Every match's sitting marked dirty, as any requeue would."""
    async with sm() as db:
        await db.execute(text("INSERT INTO review_sitting_dirty (pair_lo, pair_hi, day) "
                              "SELECT LEAST(player1_id, player2_id), GREATEST(player1_id, player2_id), "
                              "(ended_at AT TIME ZONE 'UTC')::date FROM matches ON CONFLICT DO NOTHING"))
        await db.commit()


async def _dirty(sm):
    return {(str(r["pair_lo"]), str(r["pair_hi"]), str(r["day"])) for r in await _rows(
        sm, "SELECT pair_lo, pair_hi, day FROM review_sitting_dirty")}


# -- line 26: a game corrected below the rule's minimum loses its receipt, with nothing else requeueing ----------

def test_rx_26_a_correction_alone_revokes_the_receipt(live, revs):
    async def go():
        sm = live.sm
        await _fresh(sm)
        ids = await _players(sm, *CU[:2])
        await _step_sitting(sm, ids, CU[0], CU[1], 1, "xa")
        await _drain(sm, revs.shadow)
        first = await _receipts(sm)
        corrected = await _scalar(sm, "SELECT CAST(id AS varchar) FROM matches ORDER BY ended_at LIMIT 1")
        await _exec(sm, "UPDATE matches SET duration_seconds = 10 WHERE id = CAST(:i AS uuid)", i=corrected)
        revoked = await _receipts(sm)                      # the same transaction as the edit
        await _drain(sm, revs.shadow)
        return first, corrected, revoked, await _receipts(sm)
    first, corrected, revoked, after = live.run(go())
    assert corrected in first and corrected not in revoked and corrected not in after, (first, after)
    assert (first - {corrected}) <= after, (first, after)                    # control: the others stand


def test_rx_26_an_edit_to_a_game_never_judged_dirties_nothing_control(live, revs):
    async def go():
        sm = live.sm
        await _fresh(sm)
        ids = await _players(sm, *CU[:2])
        g = await _match(sm, ids, CU[0], CU[1], "ranked_sevcuxn_000001_r1", duration_seconds=40)
        await _exec(sm, "UPDATE matches SET duration_seconds = 10 WHERE id = :i", i=g)
        return await _dirty(sm)
    assert live.run(go()) == set()


# -- P3: an eligibility edit dirties the old key, the new key and the comparison sittings --------------------------

def test_p3_an_edit_dirties_the_comparison_sittings_of_both_players(live, revs):
    async def go():
        sm = live.sm
        await _fresh(sm)
        ids = await _players(sm, *CU[:3])
        await _step_sitting(sm, ids, CU[0], CU[1], 1, "xc")
        await _step_sitting(sm, ids, CU[0], CU[2], 2, "xd")          # the same reporter, another sitting
        await _drain(sm, revs.shadow)
        g = await _scalar(sm, "SELECT CAST(id AS varchar) FROM matches WHERE player2_id = CAST(:b AS uuid) "
                              "ORDER BY ended_at LIMIT 1", b=str(ids[CU[1]]))
        await _exec(sm, "UPDATE matches SET p1_obs_batches = 41 WHERE id = CAST(:i AS uuid)", i=g)
        edit = await _dirty(sm)
        # ruling R1 (MR4): the edit's trigger only queues it; the worker's next pass, under its guard,
        # marks the edited sitting and the comparison sittings (seat_evidence._take_edits)
        await se.sitting_pass(sm, revs.shadow, limit=0, mark_limit=0)
        return ids, edit, await _dirty(sm)
    ids, edit, dirty = live.run(go())
    a, b, c = (str(ids[s]) for s in CU[:3])
    assert edit == set(), edit
    pairs = {(lo, hi) for lo, hi, _d in dirty}
    assert (min(a, b), max(a, b)) in pairs and (min(a, c), max(a, c)) in pairs, dirty


# -- line 27: a judged game invalidated loses its receipt, and restored alone is judged again ----------------------

def test_rx_27_invalidated_then_restored_alone(live, revs):
    async def go():
        sm = live.sm
        await _fresh(sm)
        ids = await _players(sm, *CU[2:4])
        g = str(await _match(sm, ids, CU[2], CU[3], "ranked_sevcuxr_000001_r1", duration_seconds=40,
                             p1_obs_batches=40))
        await _exec(sm, "UPDATE matches SET ended_at = now() - interval '1 day', "
                        "created_at = now() - interval '1 day' WHERE id = CAST(:i AS uuid)", i=g)
        await _drain(sm, revs.shadow)
        judged = await _receipts(sm)
        await _exec(sm, "UPDATE matches SET invalidated_at = now() WHERE id = CAST(:i AS uuid)", i=g)
        await _drain(sm, revs.shadow)
        invalid = await _receipts(sm)
        await _exec(sm, "UPDATE matches SET invalidated_at = NULL WHERE id = CAST(:i AS uuid)", i=g)
        await _drain(sm, revs.shadow)
        return g, judged, invalid, await _receipts(sm)
    g, judged, invalid, restored = live.run(go())
    assert g in judged and g not in invalid and g in restored, (judged, invalid, restored)


# -- line 28: a key whose rule keeps failing is judged alone; the other key of the batch is judged -----------------

def test_rx_28_with_a_limit_of_two_the_healthy_key_is_judged_in_the_first_pass(live, revs, monkeypatch):
    real = se.sitting_targets
    bad = {}

    def failing(rule):
        sql, binds = real(rule)
        return ("SELECT z.id FROM (" + sql + ") z WHERE 1 / (CASE WHEN CAST(:klo AS uuid[]) @> "
                "CAST(:rxbad AS uuid[]) THEN 0 ELSE 1 END) = 1", dict(binds, rxbad=[bad["lo"]]))

    async def go():
        sm = live.sm
        await _fresh(sm)
        ids = await _players(sm, *CU[:4])
        await _step_sitting(sm, ids, CU[0], CU[1], 1, "xe")
        await _step_sitting(sm, ids, CU[2], CU[3], 1, "xf")
        async with sm() as db:
            await se._mark_dirty(db, revs.shadow.ruleset, 1000)
            await db.commit()
        bad["lo"] = min(str(ids[CU[0]]), str(ids[CU[1]]))
        monkeypatch.setattr(se, "sitting_targets", failing)
        first = await se.sitting_pass(sm, revs.shadow, limit=2, mark_limit=1000)
        monkeypatch.setattr(se, "sitting_targets", real)
        good = await _day_games(sm, ids[CU[2]], ids[CU[3]])
        left = {lo for lo, _hi, _d in await _dirty(sm)}
        return first, good, await _receipts(sm), left
    first, good, got, left = live.run(go())
    assert good and good <= got, (first, good, got)
    assert left == {bad["lo"]}, (first, left)


# -- line 29: with tied marks only the chosen keys move ------------------------------------------------------------

def test_rx_29_the_keys_not_chosen_keep_their_marks(live, revs):
    async def go():
        sm = live.sm
        await _fresh(sm)
        ids = await _players(sm, *CU[:6])
        for i, tag in ((0, "xg"), (2, "xh"), (4, "xi")):
            await _step_sitting(sm, ids, CU[i], CU[i + 1], 1, tag)
        await se.claim_active(sm, revs.shadow.ruleset)   # the first claim seeds (refolds); the marks come after
        async with sm() as db:
            await se._mark_dirty(db, revs.shadow.ruleset, 1000)        # one transaction: one stamp, all tied
            await db.commit()
        before = {(str(r["pair_lo"]), str(r["day"])): r["marked_at"] for r in await _rows(
            sm, "SELECT pair_lo, day, marked_at FROM review_sitting_dirty")}
        await se.sitting_pass(sm, revs.shadow, limit=1, mark_limit=1000)
        after = {(str(r["pair_lo"]), str(r["day"])): r["marked_at"] for r in await _rows(
            sm, "SELECT pair_lo, day, marked_at FROM review_sitting_dirty")}
        return before, after
    before, after = live.run(go())
    assert len(before) == 3 and len(set(before.values())) == 1, before
    assert len(after) == 2 and all(after[k] == before[k] for k in after), (before, after)


# -- line 39: a revision activated again after another judges again --------------------------------------------------

def test_rx_39_restoring_the_previous_revision_judges(live, revs, monkeypatch):
    async def go():
        sm = live.sm
        await _fresh(sm)
        ids = await _players(sm, *CU[:4])
        await _step_sitting(sm, ids, CU[0], CU[1], 1, "xj")
        _point(monkeypatch, revs, revs.shadow)
        await _drain(sm, revs.shadow)
        _point(monkeypatch, revs, revs.armed)
        await _drain(sm, revs.armed)
        mid = (json.loads(await _scalar(sm, "SELECT value FROM runtime_settings WHERE key = :k", k=se.ACTIVE_KEY)),
               await _scalar(sm, "SELECT rules_rev FROM review_cursor"))
        _point(monkeypatch, revs, revs.shadow)                # the earlier revision, activated again
        await _step_sitting(sm, ids, CU[2], CU[3], 1, "xk")
        passes = await _drain(sm, revs.shadow)
        new = await _day_games(sm, ids[CU[2]], ids[CU[3]])
        mine = {str(r["match_id"]) for r in await _rows(
            sm, "SELECT match_id FROM review_judged WHERE rules_rev = :v", v=revs.shadow.ruleset.rev)}
        return (mid, passes, new, mine, await _scalar(sm, "SELECT rules_rev FROM review_cursor"),
                json.loads(await _scalar(sm, "SELECT value FROM runtime_settings WHERE key = :k", k=se.ACTIVE_KEY)))
    mid, passes, new, mine, cursor, active = live.run(go())
    # the later revision took the row first, and its seeded work reconciled (the page reads it)
    assert mid[0]["rev"] == revs.armed.ruleset.rev and mid[1] == revs.armed.ruleset.rev, mid
    assert not any(p.get("not_active") or p.get("retired_rev") for p in passes), passes
    assert new and new <= mine, (new, mine)
    assert cursor == revs.shadow.ruleset.rev and active["rev"] == revs.shadow.ruleset.rev


# -- line 40: a revision with no sitting rule still takes the row, so the older one stops posting -------------------

def test_rx_40_after_the_last_sitting_rule_is_removed_the_older_worker_writes_nothing(live, revs, nosit, monkeypatch):
    async def go():
        sm = live.sm
        await _fresh(sm)
        ids = await _players(sm, *CU[:4])
        await _step_sitting(sm, ids, CU[0], CU[1], 1, "xl")
        _point(monkeypatch, revs, revs.shadow)
        await _drain(sm, revs.shadow)
        before = (await _receipts(sm), await _findings(sm))
        _point(monkeypatch, revs, nosit)
        b = await se.sitting_pass(sm, nosit, mark_limit=1000)
        await _step_sitting(sm, ids, CU[2], CU[3], 1, "xm")
        late = await se.sitting_pass(sm, revs.shadow, mark_limit=1000)
        return before, b, late, (await _receipts(sm), await _findings(sm)), json.loads(await _scalar(
            sm, "SELECT value FROM runtime_settings WHERE key = :k", k=se.ACTIVE_KEY))
    before, b, late, after, active = live.run(go())
    assert active["rev"] == nosit.ruleset.rev, active
    assert late.get("not_active") == 1, late
    assert after == before, (before, after)


# -- line 44: a sitting judged again below its threshold loses its unposted finding --------------------------------

def test_rx_44_a_rerun_that_no_longer_fires_removes_the_unposted_finding(live, revs):
    async def go():
        sm = live.sm
        await _fresh(sm)
        ids = await _players(sm, *CU[:2])
        await _step_sitting(sm, ids, CU[0], CU[1], 1, "xn")
        await _drain(sm, revs.shadow)
        fired = await _findings(sm)
        await _exec(sm, "UPDATE matches SET p1_obs_batches = 40")      # no step any more
        await _requeue(sm)                    # requeued however (at a8f013df the edit alone requeued nothing)
        await _drain(sm, revs.shadow)
        return fired, await _findings(sm), await _receipts(sm)
    fired, after, receipts = live.run(go())
    assert fired and after == set() and receipts, (fired, after)


def test_rx_44_a_rerun_that_still_fires_keeps_the_finding_control(live, revs):
    async def go():
        sm = live.sm
        await _fresh(sm)
        ids = await _players(sm, *CU[:2])
        await _step_sitting(sm, ids, CU[0], CU[1], 1, "xo")
        await _drain(sm, revs.shadow)
        fired = await _findings(sm)
        await _requeue(sm)
        await _drain(sm, revs.shadow)
        return fired, await _findings(sm)
    fired, after = live.run(go())
    assert fired and after == fired, (fired, after)
