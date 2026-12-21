"""Round rv, lane SV4, item 1 (the judged base: U1, U2, V19, V20, V37, by the
integrator's ruling over codex-rv/design.out) against a real PostgreSQL 16.

The sitting pass runs in one REPEATABLE READ transaction and writes, inside
each rule's own savepoint, one receipt (review_judged) per game that rule's
own population admitted in its final state; the cheat page counts a sitting
check's judged games from its own receipts. The rules are the public test
kit's real sitting rule (review_testkit ID_STEP: sitting.step_ratio over
reporter.observed_batches / row.duration_s, filter pop.reporter_is_player,
min_den 17), loaded through review_rules from a built revision, over real
match rows. Steam ids are synthetic; every value is MADE UP.
"""
import os
import sys
import types
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp  # noqa: E402
import review_measures as rm  # noqa: E402
import review_testkit as tk  # noqa: E402
import seat_evidence as se  # noqa: E402
from test_seat_evidence_live import (  # noqa: E402,F401  (live, revs: the module's fixtures)
    CU, _drain, _match, _players, _rows, _scalar, _set, _step_sitting, live, revs)


async def _receipts(sm, rule_id=tk.ID_STEP):
    return {str(r["match_id"]) for r in await _rows(
        sm, "SELECT match_id FROM review_judged WHERE rule_id = :r", r=rule_id)}


async def _day_games(sm, a_id, b_id):
    return {str(r["id"]) for r in await _rows(
        sm, "SELECT id FROM matches WHERE LEAST(player1_id, player2_id) = LEAST(CAST(:a AS uuid), CAST(:b AS uuid)) "
            "AND GREATEST(player1_id, player2_id) = GREATEST(CAST(:a AS uuid), CAST(:b AS uuid))",
        a=str(a_id), b=str(b_id))}


async def _fresh(sm):
    # rx SV7 (the one authority): the active revision's row decides which revision judges. These tests run
    # the module's shadow and armed revisions in turn, so each starts with no such row, as on a new database
    async with sm() as db:
        for t in ("review_judged", "review_seen", "review_sitting_dirty", "review_cursor",
                  "seat_evidence_findings", "matches"):
            await db.execute(text("DELETE FROM %s" % t))
        await db.execute(text("DELETE FROM runtime_settings WHERE key IN (:a, :b)"),
                         {"a": "review_active_rev", "b": "review_active_reconcile"})
        await db.commit()
    await _set(sm, "seat_evidence_worker", "1")


# -- receipts: one per game the rule's own population admitted ---------------------------------------------------

def test_rv_item1_each_admitted_game_gets_its_rules_receipt_and_no_other(live, revs):
    async def go():
        sm = live.sm
        await _fresh(sm)
        ids = await _players(sm, *CU[:5])
        await _step_sitting(sm, ids, CU[0], CU[1], 1, "ra")
        await _step_sitting(sm, ids, CU[2], CU[3], 1, "rb")
        all_a = await _day_games(sm, ids[CU[0]], ids[CU[1]])
        # neighbouring inputs: under min_den (duration 10 < 17), and a reporter who is not a player (the filter)
        short = await _match(sm, ids, CU[2], CU[3], "ranked_sevrv_short", duration_seconds=10, p1_obs_batches=40,
                             minutes_ago=60 * 24)
        third = await _match(sm, ids, CU[2], CU[3], "ranked_sevrv_third", duration_seconds=40, p1_obs_batches=40,
                             minutes_ago=60 * 24, reported_by=ids[CU[4]])
        async with sm() as db:
            await db.execute(text(
                "UPDATE matches m SET ended_at = o.ended_at + interval '30 minutes', "
                "  created_at = o.ended_at + interval '30 minutes' "
                "  FROM (SELECT max(ended_at) ended_at FROM matches WHERE photon_room_id LIKE 'ranked_sevcurb%') o "
                " WHERE m.id IN (CAST(:s AS uuid), CAST(:t AS uuid))"), {"s": str(short), "t": str(third)})
            await db.commit()
        passes = await _drain(sm, revs.shadow)
        return all_a, str(short), str(third), passes, await _receipts(sm), \
            await _scalar(sm, "SELECT count(*) FROM review_sitting_dirty")
    all_a, short, third, passes, got, left = live.run(go())
    assert all(not p.get("rule_errors") for p in passes), passes
    assert all_a <= got, (all_a, got)
    assert short not in got and third not in got
    assert left == 0


def test_rv_item1_a_new_revision_judges_its_own_receipts_and_the_tab_reads_only_them(live, revs):
    # rx SV7 (the one authority): a new revision's claim refolds every game and issues its own receipts; the
    # old revision's stay (an edit revokes every revision's), and review_cursor, which the tab's count is
    # gated on, names the new revision once its work is reconciled
    async def go():
        sm = live.sm
        await _fresh(sm)
        ids = await _players(sm, *CU[:2])
        await _step_sitting(sm, ids, CU[0], CU[1], 1, "rc")
        await _drain(sm, revs.shadow)
        before = await _rows(sm, "SELECT DISTINCT rules_rev FROM review_judged ORDER BY 1")
        await _drain(sm, revs.armed)
        after = await _rows(sm, "SELECT DISTINCT rules_rev FROM review_judged ORDER BY 1")
        cur = await _scalar(sm, "SELECT rules_rev FROM review_cursor WHERE name = :n", n=se.CURSOR)
        return [r["rules_rev"] for r in before], [r["rules_rev"] for r in after], cur
    before, after, cur = live.run(go())
    assert before == [revs.shadow.ruleset.rev], before
    assert after == sorted([revs.shadow.ruleset.rev, revs.armed.ruleset.rev]), after
    assert cur == revs.armed.ruleset.rev


# -- a game of a series that has not completed: no receipt, its key waits, and is judged once complete -----------

def test_rv_item1_an_open_series_game_waits_and_is_judged_once_its_series_completes(live, revs):
    import test_title_ladder_hooks_live as lh

    async def go():
        sm = live.sm
        await _fresh(sm)
        ids = await _players(sm, *CU[:2])
        await _step_sitting(sm, ids, CU[0], CU[1], 1, "rs")
        async with sm() as db:
            ser = await lh._insert(db, "ranked_series", {"player1_id": ids[CU[0]], "player2_id": ids[CU[1]],
                                                         "status": "active"})
            await db.execute(text("UPDATE matches SET series_id = :s"), {"s": ser["id"]})
            await db.commit()
        first = await se.sitting_pass(sm, revs.shadow)
        r1 = await _receipts(sm)
        k1 = await _scalar(sm, "SELECT count(*) FROM review_sitting_dirty")
        async with sm() as db:
            await db.execute(text("UPDATE ranked_series SET status = 'completed', completed_at = now() "
                                  "WHERE id = :s"), {"s": ser["id"]})
            await db.commit()
        second = await se.sitting_pass(sm, revs.shadow)
        r2 = await _receipts(sm)
        k2 = await _scalar(sm, "SELECT count(*) FROM review_sitting_dirty")
        return first, r1, k1, second, r2, k2, await _day_games(sm, ids[CU[0]], ids[CU[1]])
    first, r1, k1, second, r2, k2, games = live.run(go())
    assert first.get("rule_errors") == 0 and r1 == set() and k1 == 1, (first, r1, k1)
    assert second.get("rule_errors") == 0 and r2 == games and k2 == 0, (second, r2, k2)


# -- a failing rule: its savepoint only; no receipt, the keys stay dirty --------------------------------------------

def test_rv_item1_a_failing_rule_writes_no_receipt_and_keeps_the_keys(live, revs, monkeypatch):
    async def go():
        sm = live.sm
        await _fresh(sm)
        ids = await _players(sm, *CU[:2])
        await _step_sitting(sm, ids, CU[0], CU[1], 1, "rf")

        def broken(rule):
            raise ValueError("made-up failure")
        monkeypatch.setattr(se, "sitting_targets", broken)
        got = await se.sitting_pass(sm, revs.shadow, mark_limit=1000)
        return got, await _receipts(sm), await _scalar(sm, "SELECT count(*) FROM review_sitting_dirty")
    got, receipts, left = live.run(go())
    assert got["rule_errors"] == 1 and receipts == set() and left == 1, (got, receipts, left)


# -- a serialization failure: the whole batch rolls back and is retried from the revision check --------------------

def test_rv_item1_a_serialization_failure_retries_the_whole_batch(live, revs, monkeypatch):
    import asyncpg.exceptions as pgx
    real, calls = se.sitting_targets, []

    def once(rule):
        calls.append(rule.id)
        if len(calls) == 1:
            raise pgx.SerializationError("made-up serialization failure")
        return real(rule)

    async def go():
        sm = live.sm
        await _fresh(sm)
        ids = await _players(sm, *CU[:2])
        await _step_sitting(sm, ids, CU[0], CU[1], 1, "rr")
        monkeypatch.setattr(se, "sitting_targets", once)
        got = await se.sitting_pass(sm, revs.shadow, mark_limit=1000)
        return (got, await _receipts(sm), await _day_games(sm, ids[CU[0]], ids[CU[1]]),
                await _scalar(sm, "SELECT count(*) FROM seat_evidence_findings WHERE scope = 'sitting'"),
                await _scalar(sm, "SELECT count(*) FROM review_sitting_dirty"))
    got, receipts, games, findings, left = live.run(go())
    assert got.get("rule_errors") == 0 and len(calls) == 2, (got, calls)
    assert receipts == games and findings == 1 and left == 0, (receipts, findings, left)


def test_rv_item1_a_marker_committing_during_the_batch_retries_it_from_a_fresh_snapshot(live, revs, monkeypatch):
    """Two sessions: while the pass holds its snapshot, another transaction re-marks the pass's key and
    commits; the pass's clearing of that key is a serialization failure, and the retried batch clears it."""
    real, calls, box = se.sitting_targets, [], {}

    async def go():
        sm = live.sm
        await _fresh(sm)
        ids = await _players(sm, *CU[:2])
        await _step_sitting(sm, ids, CU[0], CU[1], 1, "rm")
        # the rows are folded first, so the pass's own marking writes no dirty row the other session waits on
        await se.claim_active(sm, revs.shadow.ruleset)    # rx SV7: the first claim seeds (refolds); marks after
        async with sm() as db:
            await se._mark_dirty(db, revs.shadow.ruleset, 1000)
            await db.commit()

        def remark(rule):
            calls.append(rule.id)
            if len(calls) == 1:
                import asyncio
                import threading
                done = threading.Event()
                box["done"] = done

                def other():
                    loop = asyncio.new_event_loop()

                    async def bump():
                        async with sm() as db2:
                            # rx SV7: a marker writes as every real one does (an upsert on the key)
                            await db2.execute(text(
                                "INSERT INTO review_sitting_dirty (pair_lo, pair_hi, day) "
                                "SELECT pair_lo, pair_hi, day FROM review_sitting_dirty "
                                "ON CONFLICT (pair_lo, pair_hi, day) DO UPDATE SET marked_at = now()"))
                            await db2.commit()
                    loop.run_until_complete(bump())
                    loop.close()
                    done.set()
                threading.Thread(target=other).start()
                done.wait(5)                  # rx SV7: the batch holds the key it moved; the marker waits
            return real(rule)
        monkeypatch.setattr(se, "sitting_targets", remark)
        got = await se.sitting_pass(sm, revs.shadow, mark_limit=1000)
        if "done" in box:
            box["done"].wait(30)              # the marker (its own thread and loop) has committed
        return got, await _scalar(sm, "SELECT count(*) FROM review_sitting_dirty"), await _receipts(sm)
    got, left, receipts = live.run(go())
    # rx SV7: the mark is never lost: either the batch retried and judged it (the marker went first), or the
    # marker waited on the key the batch held and its upsert stands after the batch cleared the key
    assert got.get("rule_errors") == 0 and receipts, (got, calls, left)
    assert (len(calls) == 2 and left == 0) or (len(calls) == 1 and left == 1), (got, calls, left)


# -- the admission tests are parts of each operator's bound statement text ------------------------------------------

STEP_DATA = {"reporter.observed_batches": ["m.p1_obs_batches"], "row.duration_s": ["m.duration_seconds"],
             "side.shots_fired": ["m.p1_bullets_fired", "m.p2_bullets_fired"],
             "side.shots_hit": ["m.p1_bullets_hit", "m.p2_bullets_hit"]}


def _R(name, kind):
    return types.SimpleNamespace(data=STEP_DATA[name])


@pytest.mark.parametrize("op", sorted(se.SITTING_ADMITS))
def test_rv_item1_each_admission_is_written_from_its_operators_own_text(op):
    a = {"num": "reporter.observed_batches", "den": "row.duration_s", "filters": [], "window_days": 9,
         "min_den": 17, "trials": "side.shots_fired", "successes": "side.shots_hit", "stratify": "side.shots_fired"}
    bound = {"sitting.rate_vs_own": rm.sit_rate_vs_own, "sitting.binomial_vs_own": rm.sit_binomial_vs_own,
             "sitting.step_ratio": rm.sit_step_ratio}[op]
    try:
        text_ = " ".join(bound(dict(a, edges=[], num="side.shots_hit", den="side.shots_fired")
                               if op == "sitting.rate_vs_own" else dict(a, edges=[]), _R, "dirty").split())
    except KeyError:
        pytest.skip("operator reads arguments this fake lookup does not carry")
    admit = se.SITTING_ADMITS[op](a, _R)
    one = " ".join(admit.split())
    if op == "sitting.step_ratio":
        assert "m.duration_seconds >= CAST(:min_den AS int)" in text_ and "NULLIF(m.duration_seconds, 0)" in text_
        assert "m.duration_seconds >= CAST(:min_den AS int)" in one and "NULLIF(m.duration_seconds, 0)" in one
    elif op == "sitting.binomial_vs_own":
        assert "ba > 0 AND bs IS NOT NULL AND bs >= 0 AND bs <= ba" in text_
        assert "(m.p1_bullets_fired) > 0" in one and "(m.p2_bullets_hit) <= (m.p2_bullets_fired)" in one
    else:
        assert one == ""


def test_rv_item1_a_game_outside_the_rules_own_window_gets_no_receipt(live, revs):
    window = revs.shadow.ruleset.rule(tk.ID_STEP).sitting[1]["window_days"]

    async def go():
        sm = live.sm
        await _fresh(sm)
        ids = await _players(sm, *CU[:4])
        await _step_sitting(sm, ids, CU[0], CU[1], window + 2, "wo")     # outside the rule's window
        await _step_sitting(sm, ids, CU[2], CU[3], window - 2, "wi")     # inside it (the control)
        await _drain(sm, revs.shadow)
        return (await _receipts(sm), await _day_games(sm, ids[CU[0]], ids[CU[1]]),
                await _day_games(sm, ids[CU[2]], ids[CU[3]]))
    got, outside, inside = live.run(go())
    assert not (got & outside) and inside <= got, (got, outside, inside)
