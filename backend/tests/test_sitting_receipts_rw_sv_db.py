"""Round rw, lane SV5: the sitting receipts (W15-W23, V24, V37) against a real PostgreSQL 16.

The rules are the public test kit's sitting rule (review_testkit ID_STEP: sitting.step_ratio, window 9
days, min_den 17, filter pop.reporter_is_player) under the module's built revisions, over real match
rows; each step that two transactions take runs on two connections. Steam ids are synthetic; every
value is MADE UP. rx SV7: the revision order and its retirement are gone; the active revision's row
(seat_evidence.ACTIVE_KEY) is the one authority, so W15 and W16 are re-proved against it.
"""
import asyncio
import os
import sys
import threading
import time

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import review_rules as rr  # noqa: E402
import review_testkit as tk  # noqa: E402
import seat_evidence as se  # noqa: E402
import seat_evidence_pg as sp  # noqa: E402
from test_seat_evidence_live import (  # noqa: E402,F401  (live, revs: the module's fixtures)
    CU, _drain, _match, _players, _rows, _scalar, _set, _step_sitting, live, revs)
from test_sitting_receipts_rv_sv_db import _day_games, _receipts  # noqa: E402


async def _fresh(sm):
    async with sm() as db:
        for t in ("review_judged", "review_seen", "review_sitting_dirty", "review_cursor",
                  "seat_evidence_findings", "flagged_matches", "matches"):
            await db.execute(text("DELETE FROM %s" % t))
        await db.execute(text("DELETE FROM runtime_settings WHERE key IN (:a, :b)"),
                         {"a": "review_active_rev", "b": "review_active_reconcile"})
        await db.commit()
    await _set(sm, "seat_evidence_worker", "1")


async def _exec(sm, sql, **p):
    async with sm() as db:
        await db.execute(text(sql), p)
        await db.commit()


async def _shift(sm, sql, **p):
    """`sql` with the triggers off for its own transaction: the clock moving, not an edit."""
    async with sm() as db:
        await db.execute(text("SET LOCAL session_replication_role = replica"))
        await db.execute(text(sql), p)
        await db.commit()


def _other_loop(fn):
    """Run `fn(sessionmaker)` on its own event loop, thread and engine (a second connection); returns a
    started thread and the box its result lands in."""
    box = {}

    def run():
        loop = asyncio.new_event_loop()
        engine = sp.harness.bound_engine(sp.DSN, box["schema"])
        try:
            box["out"] = loop.run_until_complete(fn(async_sessionmaker(engine, expire_on_commit=False)))
        except Exception as exc:              # noqa: BLE001 -- handed to the asserting thread
            box["exc"] = exc
        finally:
            loop.run_until_complete(engine.dispose())
            loop.close()
    return box, run


def _point(monkeypatch, revs, state):
    """The rule root's `current` pointer names `state`'s revision (a re-point: a fresh change stamp)."""
    monkeypatch.setenv(rr.ROOT_ENV, revs.store)
    path = os.path.join(revs.store, rr.POINTER)
    with open(path, "w", encoding="ascii") as f:
        f.write("rules-" + state.ruleset.rev + "\n")
    st = os.lstat(path)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1000))      # strictly newer than any earlier point


# -- W15: the migration applied before the api leaves no game unjudged ---------------------------------------------

def test_rw_w15_the_first_pass_after_446_requeues_the_games_the_previous_api_cleared(live, revs):
    async def go():
        sm = live.sm
        await _fresh(sm)
        ids = await _players(sm, *CU[:2])
        await _step_sitting(sm, ids, CU[0], CU[1], 1, "fa")
        # the previous api, on its own connection: every row folded, the cursor on this revision, the sitting
        # cleared, and no receipt (it never names the table)
        await _exec(sm, "INSERT INTO review_seen (match_id, created_at) SELECT id, created_at FROM matches")
        await _exec(sm, "INSERT INTO review_cursor (name, rules_rev) VALUES ('sittings', :r) "
                        "ON CONFLICT (name) DO UPDATE SET rules_rev = EXCLUDED.rules_rev",
                    r=revs.shadow.ruleset.rev)
        before = await _receipts(sm)
        await _drain(sm, revs.shadow)
        return (before, await _receipts(sm), await _day_games(sm, ids[CU[0]], ids[CU[1]]),
                await _scalar(sm, "SELECT value FROM runtime_settings WHERE key = :k", k=se.ACTIVE_KEY),
                await _scalar(sm, "SELECT rules_rev FROM review_cursor WHERE name = :n", n=se.CURSOR))
    before, after, games, active, cursor = live.run(go())
    assert before == set() and games and games <= after, (before, after, games)
    import json
    assert json.loads(active)["rev"] == revs.shadow.ruleset.rev
    assert cursor == revs.shadow.ruleset.rev                    # reconciled: the tab reads these receipts


# -- W16: an older revision never resets a newer one's work or deletes its receipts --------------------------------

def test_rw_w16_an_older_worker_after_the_newer_commit_changes_nothing(live, revs, monkeypatch):
    async def go():
        sm = live.sm
        await _fresh(sm)
        ids = await _players(sm, *CU[:2])
        await _step_sitting(sm, ids, CU[0], CU[1], 1, "ra")
        _point(monkeypatch, revs, revs.shadow)
        await _drain(sm, revs.shadow)                 # A
        _point(monkeypatch, revs, revs.armed)
        await _drain(sm, revs.armed)                  # B claims the row and commits its receipts
        b_receipts = await _rows(sm, "SELECT rules_rev, rule_id, match_id FROM review_judged ORDER BY 1, 3")
        older = await se.sitting_pass(sm, revs.shadow, mark_limit=1000)   # A's process, still on shadow
        return (b_receipts, older, await _scalar(sm, "SELECT rules_rev FROM review_cursor"),
                await _rows(sm, "SELECT rules_rev, rule_id, match_id FROM review_judged ORDER BY 1, 3"),
                await _scalar(sm, "SELECT value FROM runtime_settings WHERE key = :k", k=se.ACTIVE_KEY))
    b_receipts, older, cursor, after, active = live.run(go())
    import json
    assert b_receipts and revs.armed.ruleset.rev in {r["rules_rev"] for r in b_receipts}
    assert older.get("not_active") == 1, older
    assert cursor == revs.armed.ruleset.rev and after == b_receipts
    assert json.loads(active)["rev"] == revs.armed.ruleset.rev


def test_rw_w16_an_older_worker_waiting_on_the_row_writes_nothing_after_the_claim(live, revs, monkeypatch):
    """Two connections: A (the older revision) is inside its batch holding the active row FOR SHARE; B's
    claim waits on that lock (FOR UPDATE), commits after A, and from then on A's next batch finds the row
    naming B and writes nothing."""
    real, calls = se.sitting_targets, []
    box, run = _other_loop(lambda sm2: se.claim_active(sm2, revs.armed.ruleset))
    box["schema"] = live.case.schema

    def pause(rule):
        calls.append(rule.id)
        if len(calls) == 1:
            _point(monkeypatch, revs, revs.armed)
            t = threading.Thread(target=run)
            t.start()
            box["t"] = t
            time.sleep(4)                         # B's claim waits on the row A holds FOR SHARE
            box["early"] = "out" in box           # it has not got through
        return real(rule)

    async def go():
        sm = live.sm
        await _fresh(sm)
        ids = await _players(sm, *CU[:2])
        await _step_sitting(sm, ids, CU[0], CU[1], 1, "rw")
        _point(monkeypatch, revs, revs.shadow)
        assert await se.claim_active(sm, revs.shadow.ruleset) == "claimed"
        monkeypatch.setattr(se, "sitting_targets", pause)
        a = await se.sitting_pass(sm, revs.shadow, mark_limit=1000)
        box["t"].join(90)
        monkeypatch.setattr(se, "sitting_targets", real)
        a_receipts = await _rows(sm, "SELECT rules_rev, rule_id, match_id FROM review_judged ORDER BY 1, 3")
        late = await se.sitting_pass(sm, revs.shadow, mark_limit=1000)
        return (a, late, a_receipts,
                await _rows(sm, "SELECT rules_rev, rule_id, match_id FROM review_judged ORDER BY 1, 3"))
    a, late, a_receipts, after = live.run(go())
    assert "exc" not in box, box.get("exc")
    assert box["early"] is False, "the claim did not wait for the batch holding the row"
    assert box["out"] == "claimed" and a.get("rule_errors") == 0, (a, box.get("out"))
    assert late.get("not_active") == 1 and after == a_receipts, late


# -- W17: marking outside a rule's window keeps the receipts the tab reads -----------------------------------------

def test_rw_w17_a_receipt_outlives_the_rules_window_up_to_the_tabs_widest_window(live, revs):
    async def go():
        sm = live.sm
        await _fresh(sm)
        ids = await _players(sm, *CU[:2])
        await _step_sitting(sm, ids, CU[0], CU[1], 2, "wk")
        await _drain(sm, revs.shadow)
        first = await _receipts(sm)
        # another connection: the games are now 12 days old (the rule reads 9); a pass marks. rx SV7: time passing
        # is no edit, so the shift runs with the eligibility triggers off (session_replication_role, this
        # transaction only); an edit revokes its receipts (test_rx_sv7_sitting_db)
        await _shift(sm, "UPDATE matches SET ended_at = ended_at - interval '10 days', "
                        "created_at = created_at - interval '10 days'")
        await se.sitting_pass(sm, revs.shadow, mark_limit=1000)
        kept = await _receipts(sm)
        # control: past 30 days a receipt goes
        await _shift(sm, "UPDATE matches SET ended_at = ended_at - interval '20 days', "
                        "created_at = created_at - interval '20 days'")
        await se.sitting_pass(sm, revs.shadow, mark_limit=1000)
        return first, kept, await _receipts(sm)
    first, kept, gone = live.run(go())
    assert first and kept == first and gone == set(), (first, kept, gone)


# -- W18: a game whose eligibility changes loses its receipt --------------------------------------------------------

def test_rw_w18_a_game_corrected_below_the_rules_minimum_loses_its_receipt(live, revs):
    async def go():
        sm = live.sm
        await _fresh(sm)
        ids = await _players(sm, *CU[:2])
        await _step_sitting(sm, ids, CU[0], CU[1], 1, "el")
        await _drain(sm, revs.shadow)
        first = await _receipts(sm)
        corrected = await _scalar(sm, "SELECT CAST(id AS varchar) FROM matches ORDER BY ended_at LIMIT 1")
        await _exec(sm, "UPDATE matches SET duration_seconds = 10 WHERE id = CAST(:i AS uuid)", i=corrected)
        # a fifth game of the same sitting marks it again
        fifth = await _match(sm, ids, CU[0], CU[1], "ranked_sevcuel_000009_r9", duration_seconds=40,
                             p1_obs_batches=120)
        await _exec(sm, "UPDATE matches SET ended_at = (SELECT max(ended_at) FROM matches WHERE id <> :i) "
                        "+ interval '1 minute', created_at = now() - interval '1 hour' WHERE id = :i", i=fifth)
        await _drain(sm, revs.shadow)
        return first, corrected, str(fifth), await _receipts(sm)
    first, corrected, fifth, after = live.run(go())
    assert corrected in first and corrected not in after, (first, after)
    assert fifth in after and (first - {corrected}) <= after                 # control: the others stand


# -- W19: a game restored inside the window is judged ---------------------------------------------------------------

def test_rw_w19_a_game_invalidated_when_marked_and_restored_later_is_judged(live, revs):
    async def go():
        sm = live.sm
        await _fresh(sm)
        ids = await _players(sm, *CU[2:4])
        g = await _match(sm, ids, CU[2], CU[3], "ranked_sevcurs_000001_r1", duration_seconds=40,
                         p1_obs_batches=40)
        await _exec(sm, "UPDATE matches SET ended_at = now() - interval '1 day', "
                        "created_at = now() - interval '1 day', invalidated_at = now() WHERE id = :i", i=g)
        await _drain(sm, revs.shadow)
        while_invalid = await _receipts(sm)
        await _exec(sm, "UPDATE matches SET invalidated_at = NULL WHERE id = :i", i=g)
        await _drain(sm, revs.shadow)
        return str(g), while_invalid, await _receipts(sm)
    g, while_invalid, after = live.run(go())
    assert g not in while_invalid and g in after, (while_invalid, after)


# -- W20: a game created outside the horizon but ended inside it is judged ----------------------------------------

def test_rw_w20_a_game_created_before_the_horizon_and_ended_inside_it_is_judged(live, revs):
    async def go():
        sm = live.sm
        await _fresh(sm)
        ids = await _players(sm, *CU[4:6])
        g = await _match(sm, ids, CU[4], CU[5], "ranked_sevcuhz_000001_r1", duration_seconds=40,
                         p1_obs_batches=40)
        await _exec(sm, "UPDATE matches SET created_at = now() - interval '10 days', "
                        "ended_at = now() - interval '1 day' WHERE id = :i", i=g)
        await _drain(sm, revs.shadow)
        return str(g), await _receipts(sm)
    g, after = live.run(go())
    assert g in after, after


# -- W21: a failing sitting does not block the queue ---------------------------------------------------------------

def test_rw_w21_a_sitting_whose_rule_keeps_failing_goes_behind_the_others(live, revs, monkeypatch):
    real = se.sitting_targets
    bad = {}

    def failing(rule):
        sql, binds = real(rule)
        # the rule fails whenever the batch holds the bad key (a division by zero inside its savepoint)
        return ("SELECT z.id FROM (" + sql + ") z WHERE 1 / (CASE WHEN CAST(:klo AS uuid[]) @> "
                "CAST(:rwbad AS uuid[]) THEN 0 ELSE 1 END) = 1", dict(binds, rwbad=[bad["lo"]]))

    async def go():
        sm = live.sm
        await _fresh(sm)
        ids = await _players(sm, *CU[:4])
        await _step_sitting(sm, ids, CU[0], CU[1], 1, "qa")
        await _step_sitting(sm, ids, CU[2], CU[3], 1, "qb")
        async with sm() as db:                    # both sittings marked in one transaction: one stamp
            await se._mark_dirty(db, revs.shadow.ruleset, 1000)
            await db.commit()
        first = (await _rows(sm, "SELECT CAST(pair_lo AS varchar) lo FROM review_sitting_dirty "
                                 "ORDER BY marked_at, pair_lo, pair_hi, day LIMIT 1"))[0]["lo"]
        bad["lo"] = first
        monkeypatch.setattr(se, "sitting_targets", failing)
        passes = [await se.sitting_pass(sm, revs.shadow, limit=1, mark_limit=1000) for _ in range(3)]
        monkeypatch.setattr(se, "sitting_targets", real)
        pairs = [(CU[0], CU[1]), (CU[2], CU[3])]
        good = next(p for p in pairs if min(str(ids[p[0]]), str(ids[p[1]])) != first)
        other = await _day_games(sm, ids[good[0]], ids[good[1]])
        left = await _rows(sm, "SELECT CAST(pair_lo AS varchar) lo FROM review_sitting_dirty")
        return passes, other, await _receipts(sm), [r["lo"] for r in left], first
    passes, other, got, left, first = live.run(go())
    assert passes[0]["rule_errors"] == 1, passes
    assert other and other <= got, (other, got, passes)
    assert left == [first], left


# -- W22: the batch limit bounds the work, not the result ----------------------------------------------------------

def test_rw_w22_with_tied_marks_a_pass_of_limit_one_reads_one_sitting(live, revs, monkeypatch):
    rs = revs.shadow.ruleset
    seen = []
    real_items = rs.sitting_items

    def counting(rule, rows):
        seen.append(len(rows))
        return real_items(rule, rows)

    async def go():
        sm = live.sm
        await _fresh(sm)
        ids = await _players(sm, *CU[:6])
        for a, b, tag in ((0, 1, "ta"), (2, 3, "tb"), (4, 5, "tc")):
            await _step_sitting(sm, ids, CU[a], CU[b], 1, tag)
        await se.claim_active(sm, rs)                 # rx SV7: the first claim seeds (refolds); marks after
        async with sm() as db:
            await se._mark_dirty(db, rs, 1000)
            await db.commit()
        tied = await _scalar(sm, "SELECT count(DISTINCT marked_at) FROM review_sitting_dirty")
        monkeypatch.setattr(rs, "sitting_items", counting)
        got = await se.sitting_pass(sm, revs.shadow, limit=1, mark_limit=1000)
        monkeypatch.setattr(rs, "sitting_items", real_items)
        stamps = await _scalar(sm, "SELECT count(DISTINCT marked_at) FROM review_sitting_dirty")
        return tied, got, stamps, await _scalar(sm, "SELECT count(*) FROM review_sitting_dirty")
    tied, got, stamps, left = live.run(go())
    assert tied == 1 and got.get("rule_errors") == 0
    assert seen == [1], seen                       # the rule read the chosen sitting alone
    assert left == 2 and stamps == 1               # rx line 29: the two others wait, their marks untouched


# -- W23 and V24: a repost keeps the flag on the finding's game and never empties its items -------------------------

def test_rw_w23_v24_a_repost_moves_the_flag_to_the_findings_game_and_keeps_an_item(live, revs):
    rs = revs.armed.ruleset
    names = ["Assembly%032d" % i for i in range(64)]

    async def go():
        sm = live.sm
        await _fresh(sm)
        ids = await _players(sm, *CU[:2])
        g1 = await _match(sm, ids, CU[0], CU[1], "ranked_sevcurp_000001_r1")
        g2 = await _match(sm, ids, CU[0], CU[1], "ranked_sevcurp_000002_r2")
        async with sm() as db:
            fid = await se.upsert_finding(db, "game", "rw-w23", tk.ID_GAP, rs.rev, g1, {"items": [{"x": 1}]})
            first = await se.post_finding(db, fid, rs)
            await db.commit()
        async with sm() as db:
            await se.upsert_finding(db, "game", "rw-w23", tk.ID_GAP, rs.rev, g2, {"items": [{"asm": names}]})
            second = await se.post_finding(db, fid, rs)
            await db.commit()
        flags = await _rows(sm, "SELECT match_id, flag_details FROM flagged_matches")
        return str(g1), str(g2), first, second, flags
    g1, g2, first, second, flags = live.run(go())
    assert (first, second) == ("posted", "updated") and len(flags) == 1
    det = flags[0]["flag_details"]
    det = det if isinstance(det, dict) else __import__("json").loads(det)
    assert str(flags[0]["match_id"]) == g2, (g1, g2, flags[0]["match_id"])
    assert len(det["items"]) == 1 and 0 < len(det["items"][0]["asm"]) < 64, det


# -- V37: the receipts and the rule read one snapshot ----------------------------------------------------------------

def test_rw_v37_a_series_completed_during_the_pass_is_judged_by_the_next_pass(live, revs, monkeypatch):
    """Two connections: the series completes and commits on another connection while the pass runs, after
    its snapshot. The pass's rule read the series games (its finding names one of them); no receipt is
    written for them (that snapshot sees the series open) and the key stays dirty; the next pass writes
    every receipt and clears the key."""
    import test_title_ladder_hooks_live as lh
    real, calls, ser = se.sitting_targets, [], {}

    async def complete(sm2):
        async with sm2() as db2:
            await db2.execute(text("UPDATE ranked_series SET status = 'completed', completed_at = now() "
                                   "WHERE id = :s"), {"s": ser["id"]})
            await db2.commit()
        return True
    box, run = _other_loop(complete)
    box["schema"] = live.case.schema

    def during(rule):
        calls.append(rule.id)
        if len(calls) == 1:
            t = threading.Thread(target=run)
            t.start()
            t.join(60)
        return real(rule)

    async def go():
        sm = live.sm
        await _fresh(sm)
        ids = await _players(sm, *CU[:2])
        await _step_sitting(sm, ids, CU[0], CU[1], 1, "sv")
        async with sm() as db:
            s = await lh._insert(db, "ranked_series", {"player1_id": ids[CU[0]], "player2_id": ids[CU[1]],
                                                       "status": "active"})
            await db.execute(text("UPDATE matches SET series_id = :s"), {"s": s["id"]})
            await db.commit()
        ser["id"] = s["id"]
        monkeypatch.setattr(se, "sitting_targets", during)
        first = await se.sitting_pass(sm, revs.shadow, mark_limit=1000)
        monkeypatch.setattr(se, "sitting_targets", real)
        r1 = await _receipts(sm)
        k1 = await _scalar(sm, "SELECT count(*) FROM review_sitting_dirty")
        f1 = await _rows(sm, "SELECT CAST(match_id AS varchar) m FROM seat_evidence_findings WHERE scope = 'sitting'")
        second = await se.sitting_pass(sm, revs.shadow, mark_limit=1000)
        return (first, r1, k1, f1, second, await _receipts(sm),
                await _scalar(sm, "SELECT count(*) FROM review_sitting_dirty"),
                await _day_games(sm, ids[CU[0]], ids[CU[1]]))
    first, r1, k1, f1, second, r2, k2, games = live.run(go())
    assert box.get("out") is True, box
    assert first.get("rule_errors") == 0 and r1 == set() and k1 == 1, (first, r1, k1)
    assert len(f1) == 1 and f1[0]["m"] in games, f1          # the rule read the series games
    assert second.get("rule_errors") == 0 and r2 == games and k2 == 0, (second, r2, k2)
