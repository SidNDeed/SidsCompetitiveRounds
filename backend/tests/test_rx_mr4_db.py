"""Builder MR4, the integrator's rulings R1, R3 and R4 against a real PostgreSQL 16 (R2's live proof is
test_rx_sv7_db.test_rx_31_a_purged_game_s_unposted_findings_are_retired_never_deleted).

R1  a settle, a rating or xp write fires nothing; a settle never waits on a judging worker that holds the
    authority row FOR SHARE and its dirty key; an eligibility edit revokes and queues; 446's rollback cycle.
R3  with no rule pointer, an api makes no claim on review_active_rev and judges nothing.
R4  the cheat page's revision is the authority row's, read in the read's own snapshot.
The rules are the public test kit's sitting rule under the module's built revisions (test_seat_evidence_live's
`revs`) over real match rows. Steam ids are synthetic; every value is MADE UP.
"""
import json
import os
import sys
import types

from sqlalchemy import text

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)


import pytest  # noqa: E402

import admin_cheat_page as cp  # noqa: E402
import review_rules as rr  # noqa: E402
import seat_evidence as se  # noqa: E402
from test_seat_evidence_live import (  # noqa: E402,F401  (live, revs: the module's fixtures)
    CU, _drain, _players, _rows, _scalar, _step_sitting, live, revs)
from test_sitting_receipts_rv_sv_db import _receipts  # noqa: E402
from test_sitting_receipts_rw_sv_db import _exec, _fresh  # noqa: E402


async def _dirty(sm):
    return {(str(r["pair_lo"]), str(r["pair_hi"]), str(r["day"])) for r in await _rows(
        sm, "SELECT pair_lo, pair_hi, day FROM review_sitting_dirty")}


async def _queued(sm, g):
    return await _scalar(sm, "SELECT count(*) FROM review_edits WHERE match_id = CAST(:i AS uuid)", i=g)


async def _judged_sitting(sm, revs, tag):
    """One sitting of four games judged under the shadow revision: its receipts."""
    await _fresh(sm)
    ids = await _players(sm, *CU[:2])
    await _step_sitting(sm, ids, CU[0], CU[1], 1, tag)
    await _drain(sm, revs.shadow)
    return await _receipts(sm)


SETTLE = ("UPDATE matches SET winner_id = player2_id, p1_rounds_won = 2, p2_rounds_won = 5, "
          "p1_points_total = 7, p2_points_total = 9 WHERE id = CAST(:i AS uuid)")
XP = "UPDATE matches SET p1_xp_gained = 120, p2_xp_gained = 80 WHERE id = CAST(:i AS uuid)"


# -- R1: a write that changes no eligibility column fires nothing ---------------------------------------------------

def test_r1_a_settle_and_an_xp_write_fire_nothing(live, revs):
    async def go():
        sm = live.sm
        judged = await _judged_sitting(sm, revs, "ma")
        g = sorted(judged)[0]
        await _exec(sm, SETTLE, i=g)
        await _exec(sm, XP, i=g)
        return judged, await _receipts(sm), await _dirty(sm), await _queued(sm, g)
    judged, after, dirty, queued = live.run(go())
    assert judged and after == judged, (judged, after)
    assert dirty == set() and queued == 0, (dirty, queued)


EDIT = "UPDATE matches SET duration_seconds = 10 WHERE id = CAST(:i AS uuid)"      # below the rule's minimum


def test_r1_an_eligibility_edit_still_revokes_and_the_next_pass_marks_its_sitting(live, revs):
    async def go():
        sm = live.sm
        judged = await _judged_sitting(sm, revs, "mb")
        g = sorted(judged)[0]
        await _exec(sm, EDIT, i=g)
        after, queued = await _receipts(sm), await _queued(sm, g)
        await se.sitting_pass(sm, revs.shadow, limit=0, mark_limit=0)
        return g, after, queued, await _queued(sm, g), await _dirty(sm)
    g, after, queued, left, dirty = live.run(go())
    assert g not in after and queued == 2 and left == 0 and len(dirty) == 1, (after, queued, left, dirty)


def test_r1_a_deleted_game_is_queued_and_its_sitting_judged_again(live, revs):
    async def go():
        sm = live.sm
        judged = await _judged_sitting(sm, revs, "me")
        g = sorted(judged)[0]
        await _exec(sm, "DELETE FROM matches WHERE id = CAST(:i AS uuid)", i=g)
        after, queued = await _receipts(sm), await _queued(sm, g)
        await se.sitting_pass(sm, revs.shadow, limit=0, mark_limit=0)
        return g, after, queued, await _dirty(sm)
    g, after, queued, dirty = live.run(go())
    assert g not in after and queued == 1 and len(dirty) == 1, (after, queued, dirty)


def test_r1_an_edit_of_a_game_never_folded_marks_nothing_control(live, revs):
    async def go():
        sm = live.sm
        await _fresh(sm)
        ids = await _players(sm, *CU[:2])
        await _step_sitting(sm, ids, CU[0], CU[1], 1, "mf")
        await se.claim_active(sm, revs.shadow.ruleset)
        await se.sitting_pass(sm, revs.shadow, limit=0, mark_limit=0)
        return await _dirty(sm), await _scalar(sm, "SELECT count(*) FROM review_edits")
    assert live.run(go()) == (set(), 0)


def test_r1_a_receipt_a_running_batch_commits_after_the_edit_is_corrected_by_the_next_passes(live, revs):
    async def go():
        sm = live.sm
        judged = await _judged_sitting(sm, revs, "mg")
        g = sorted(judged)[0]
        await _exec(sm, EDIT, i=g)
        # a batch that read the game before the edit commits its receipt after it
        await _exec(sm, "INSERT INTO review_judged (rules_rev, rule_id, match_id) "
                        "SELECT rules_rev, rule_id, CAST(:i AS uuid) FROM review_judged LIMIT 1", i=g)
        stale = await _receipts(sm)
        await se.sitting_pass(sm, revs.shadow)
        return g, stale, await _receipts(sm)
    g, stale, after = live.run(go())
    assert g in stale and g not in after and after, (stale, after)


@pytest.mark.parametrize("write", [SETTLE, XP, EDIT], ids=["settle", "xp", "eligibility"])
def test_r1_a_match_write_does_not_wait_on_a_worker_holding_the_authority_and_the_key(live, revs, write):
    async def go():
        sm = live.sm
        judged = await _judged_sitting(sm, revs, "mc")
        g = sorted(judged)[0]
        key = (await _rows(sm, "SELECT LEAST(player1_id, player2_id) lo, GREATEST(player1_id, player2_id) hi, "
                               "(ended_at AT TIME ZONE 'UTC')::date d FROM matches WHERE id = CAST(:i AS uuid)",
                           i=g))[0]
        async with sm() as worker, sm() as settle:
            # the judging worker: the authority row FOR SHARE (judging_guard) and the game's dirty key written,
            # both held until it commits
            assert (await worker.execute(text(
                "SELECT value FROM runtime_settings WHERE key = :k FOR SHARE"), {"k": se.ACTIVE_KEY})).first()
            await worker.execute(text(
                "INSERT INTO review_sitting_dirty (pair_lo, pair_hi, day) VALUES (:lo, :hi, :d) "
                "ON CONFLICT (pair_lo, pair_hi, day) DO UPDATE SET marked_at = now()"),
                {"lo": key["lo"], "hi": key["hi"], "d": key["d"]})
            # and the game's receipts issued again (every pass over their sitting does)
            assert (await worker.execute(text("UPDATE review_judged SET judged_at = now() "
                                              "WHERE match_id = CAST(:i AS uuid)"), {"i": g})).rowcount
            await settle.execute(text("SET LOCAL lock_timeout = '2s'"))
            await settle.execute(text(write), {"i": g})
            await settle.commit()                      # never waits on the worker
            await worker.commit()
        held = await _receipts(sm)
        await se.sitting_pass(sm, revs.shadow)         # takes the queued edit and judges the sitting again
        return g, judged, held, await _receipts(sm)
    g, judged, held, after = live.run(go())
    assert held == judged                              # the edit passed over the receipt the worker held
    assert after == (judged - {g} if write == EDIT else judged)


# -- R1, the landing kit: 446 forward, its rollback, 446 forward again -------------------------------------------------

def test_r1_446_forward_rollback_forward(live, revs):
    def sql(name):
        with open(os.path.join(HERE, "..", "sql", name), encoding="utf-8") as f:
            return f.read()

    async def state(conn):
        trig = {r[0] for r in await conn.fetch(
            "SELECT t.tgname FROM pg_trigger t WHERE t.tgrelid = 'matches'::regclass AND NOT t.tgisinternal "
            "AND t.tgname LIKE 'trg_review_eligibility%'")}
        fn = await conn.fetchval("SELECT count(*) FROM pg_proc WHERE proname = 'review_eligibility_edit' "
                                 "AND pronamespace = current_schema()::regnamespace")
        rows = await conn.fetchval("SELECT count(*) FROM review_judged")        # raises were the table gone
        return trig, fn, rows

    async def go():
        sm, conn = live.sm, live.case.conn
        judged = await _judged_sitting(sm, revs, "mh")
        g, h = sorted(judged)[:2]
        out = []
        for name in ("446_review_judged.sql", "rollback_446_review_judged.sql", "rollback_446_review_judged.sql",
                     "446_review_judged.sql"):
            await conn.execute(sql(name))
            out.append(await state(conn))
            if name.startswith("rollback"):
                await _exec(sm, EDIT, i=g)                     # a match write with no trigger: nothing revoked
                out[-1] += (g in await _receipts(sm),)
        await _exec(sm, EDIT, i=h)                             # the triggers work again
        return len(judged), out, h in await _receipts(sm)
    n, out, kept = live.run(go())
    both = {"trg_review_eligibility_update", "trg_review_eligibility_delete"}
    assert out == [(both, 1, n), (set(), 0, n, True), (set(), 0, n, True), (both, 1, n)], out
    assert kept is False


# -- R3: no pointer, no claim, nothing judged -------------------------------------------------------------------------

def test_r3_with_no_rule_pointer_an_api_claims_nothing_and_judges_nothing(live, revs, tmp_path, monkeypatch):
    monkeypatch.setattr(se, "activation_of", getattr(se.activation_of, "real", se.activation_of))
    monkeypatch.setenv(rr.ROOT_ENV, str(tmp_path))          # a rule root with no `current` pointer

    async def go():
        sm = live.sm
        await _fresh(sm)
        ids = await _players(sm, *CU[:2])
        await _step_sitting(sm, ids, CU[0], CU[1], 1, "md")
        claim = await se.claim_active(sm, revs.shadow.ruleset)
        out = await se.sitting_pass(sm, revs.shadow)
        return (claim, out, await _receipts(sm),
                await _scalar(sm, "SELECT count(*) FROM runtime_settings WHERE key = :k", k=se.ACTIVE_KEY))
    claim, out, receipts, rows = live.run(go())
    assert claim == "unknown" and rows == 0, (claim, rows)
    assert out.get("not_active") == 1 and receipts == set(), (out, receipts)


def test_r3_with_a_pointer_naming_the_revision_the_api_claims_control(live, revs, tmp_path, monkeypatch):
    monkeypatch.setattr(se, "activation_of", getattr(se.activation_of, "real", se.activation_of))
    monkeypatch.setenv(rr.ROOT_ENV, str(tmp_path))
    os.makedirs(os.path.join(str(tmp_path), "rules-" + revs.shadow.ruleset.rev))
    with open(os.path.join(str(tmp_path), rr.POINTER), "w", encoding="ascii") as f:
        f.write("rules-" + revs.shadow.ruleset.rev + "\n")

    async def go():
        await _fresh(live.sm)
        return await se.claim_active(live.sm, revs.shadow.ruleset)
    assert live.run(go()) == "claimed"


def test_r3_a_row_from_an_earlier_claim_lets_no_api_without_a_pointer_judge(live, revs, tmp_path, monkeypatch):
    real = getattr(se.activation_of, "real", se.activation_of)

    async def go():
        sm = live.sm
        await _fresh(sm)
        claim = await se.claim_active(sm, revs.shadow.ruleset)          # the row names this revision
        ids = await _players(sm, *CU[:2])
        await _step_sitting(sm, ids, CU[0], CU[1], 1, "mi")
        monkeypatch.setattr(se, "activation_of", real)                  # and then the pointer is gone
        monkeypatch.setenv(rr.ROOT_ENV, str(tmp_path))
        return claim, await se.sitting_pass(sm, revs.shadow), await _receipts(sm)
    claim, out, receipts = live.run(go())
    assert claim == "claimed" and out.get("not_active") == 1 and receipts == set(), (claim, out, receipts)


# -- R4: the page's revision is the authority row's, in the read's snapshot -----------------------------------------

def _authority(rev):
    return json.dumps({"rev": rev, "activated_ns": 5, "horizon_days": 30})


def test_r4_the_page_reads_the_authority_row_in_its_own_snapshot(live, monkeypatch):
    loaded = types.SimpleNamespace(rev="r0mr4live001", rules=[])
    monkeypatch.setattr(cp, "loaded_rules", lambda: ("loaded", loaded, None))

    async def go():
        sm = live.sm
        await _fresh(sm)
        await _exec(sm, "INSERT INTO runtime_settings (key, value) VALUES (:k, :v)",
                    k=se.ACTIVE_KEY, v=_authority(loaded.rev))
        async with sm() as db:
            await cp.begin_snapshot(db)
            first = await cp.active_rules(db)
            # another api claims a newer revision and commits while the read is open
            await _exec(sm, "UPDATE runtime_settings SET value = :v WHERE key = :k",
                        k=se.ACTIVE_KEY, v=_authority("r0mr4live002"))
            same = await cp.active_rules(db)
            await db.rollback()
        async with sm() as db:
            await cp.begin_snapshot(db)
            later = await cp.active_rules(db)
            await db.rollback()
        return first, same, later
    first, same, later = live.run(go())
    assert first[0] == "loaded" and first[1] is loaded
    assert same[0] == "loaded" and same[1] is loaded             # one snapshot: the row as the read began
    assert later[0] == cp.INACTIVE and later[1] is None and "r0mr4live002" in later[2]
