-- 446_review_judged.sql
--
-- WHAT. The sitting checks' receipts, and the triggers that keep them true when
-- a game is edited.
--
-- review_judged, the receipts: one row per (rule set revision, sitting rule,
-- game), written only for a SUCCESSFUL judgment of an ELIGIBLE game: inside the
-- rule's own savepoint in the sitting pass (seat_evidence._judge_rule), for each
-- game that rule's own population admitted in its final state. The cheat page
-- counts a sitting check's judged games from its own receipts under the active
-- revision.
--
-- review_eligibility_edit, run AFTER UPDATE (a row that changed) and AFTER
-- DELETE on matches. When a game the sitting pass has folded (a review_seen
-- row) or holds a receipt for is edited or deleted, the function, IN THE EDIT'S
-- OWN TRANSACTION:
--   1. marks dirty the game's old and new sitting keys (pair, UTC day), and,
--      while the active revision's row (runtime_settings 'review_active_rev')
--      names its widest window, every sitting key of either player's ranked
--      games inside that window (the comparison sittings whose baseline the
--      game is part of), each by an upsert that moves an existing key's
--      marked_at;
--   2. then revokes every receipt of the game, under every revision.
-- Without the lane's tables (a rollback of 368) the function does nothing, so
-- a match write never fails over this lane.
-- The order matters: a sitting batch running at the same time over the
-- game's old key writes that key's dirty row before it commits, so the two
-- transactions conflict on the row and the batch (REPEATABLE READ) is retried
-- from its guard, or the edit waits for the batch and then revokes the receipt
-- the batch committed. The next pass judges the marked keys again under the
-- active revision and issues the receipts the edited game still earns. An
-- edit of a game the pass has never folded changes nothing here (the fold reads
-- it as it then stands).
--
-- The active revision itself is the runtime_settings row (seat_evidence
-- .claim_active and judging_guard). The earlier form of this migration also
-- created review_rev_order; this form does not, and an installation that
-- applied the earlier form keeps that table, which this build never names.
--
-- No foreign key: the rows name games the way review_seen does. Receipts
-- leave once their game is gone, or once it ended outside both the active
-- revision's widest window and the cheat page's widest window.
--
-- ORDER: apply this file, then deploy the api that writes and reads it. The
-- landing replaces the primary's api container (up -d --build), so old and new
-- workers overlap at most through the rebuild, and an old worker that runs on
-- writes nothing once the new one has claimed the active revision. No judging
-- worker runs on the standby (main.py starts review_worker_loop only on the
-- primary; the standby's database is read-only).
--
-- FORM: BEGIN, the four SET LOCAL lines, the IF NOT EXISTS table and index,
-- CREATE OR REPLACE FUNCTION, the two triggers (each dropped if present, then
-- created), COMMIT. A second run changes nothing.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

CREATE TABLE IF NOT EXISTS review_judged (
    rules_rev   VARCHAR(16) NOT NULL,
    rule_id     VARCHAR(16) NOT NULL,
    match_id    UUID        NOT NULL,
    judged_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT review_judged_pk PRIMARY KEY (rules_rev, rule_id, match_id)
);
CREATE INDEX IF NOT EXISTS ix_review_judged_match ON review_judged (match_id);

CREATE OR REPLACE FUNCTION review_eligibility_edit() RETURNS trigger
LANGUAGE plpgsql AS $fn$
DECLARE
    horizon integer;
    ids uuid[];
BEGIN
    -- a match write never fails over this lane: without its tables (368 rolled back) the function does nothing
    IF to_regclass('review_seen') IS NULL OR to_regclass('review_judged') IS NULL
       OR to_regclass('review_sitting_dirty') IS NULL THEN
        RETURN NULL;
    END IF;
    IF NOT (EXISTS (SELECT 1 FROM review_seen s WHERE s.match_id = OLD.id)
            OR EXISTS (SELECT 1 FROM review_judged j WHERE j.match_id = OLD.id)) THEN
        RETURN NULL;
    END IF;
    IF TG_OP = 'UPDATE' THEN
        ids := ARRAY[OLD.player1_id, OLD.player2_id, NEW.player1_id, NEW.player2_id];
        INSERT INTO review_sitting_dirty (pair_lo, pair_hi, day)
        SELECT DISTINCT LEAST(x.p1, x.p2), GREATEST(x.p1, x.p2), (x.e AT TIME ZONE 'UTC')::date
          FROM (VALUES (OLD.player1_id, OLD.player2_id, OLD.ended_at),
                       (NEW.player1_id, NEW.player2_id, NEW.ended_at)) AS x(p1, p2, e)
         WHERE x.e IS NOT NULL AND x.p1 IS NOT NULL AND x.p2 IS NOT NULL AND x.p1 <> x.p2
        ON CONFLICT (pair_lo, pair_hi, day) DO UPDATE SET marked_at = now();
    ELSE
        ids := ARRAY[OLD.player1_id, OLD.player2_id];
        INSERT INTO review_sitting_dirty (pair_lo, pair_hi, day)
        SELECT LEAST(OLD.player1_id, OLD.player2_id), GREATEST(OLD.player1_id, OLD.player2_id),
               (OLD.ended_at AT TIME ZONE 'UTC')::date
         WHERE OLD.ended_at IS NOT NULL AND OLD.player1_id IS NOT NULL AND OLD.player2_id IS NOT NULL
           AND OLD.player1_id <> OLD.player2_id
        ON CONFLICT (pair_lo, pair_hi, day) DO UPDATE SET marked_at = now();
    END IF;
    BEGIN
        SELECT CAST(CAST(value AS jsonb) ->> 'horizon_days' AS integer) INTO horizon
          FROM runtime_settings WHERE key = 'review_active_rev';
    EXCEPTION WHEN others THEN
        horizon := NULL;
    END;
    IF horizon IS NOT NULL AND horizon > 0 THEN
        INSERT INTO review_sitting_dirty (pair_lo, pair_hi, day)
        SELECT DISTINCT LEAST(m.player1_id, m.player2_id), GREATEST(m.player1_id, m.player2_id),
               (m.ended_at AT TIME ZONE 'UTC')::date
          FROM matches m
         WHERE (m.player1_id = ANY(ids) OR m.player2_id = ANY(ids))
           AND m.is_ranked IS TRUE AND m.player1_id <> m.player2_id
           AND m.ended_at > now() - make_interval(days => horizon)
        ON CONFLICT (pair_lo, pair_hi, day) DO UPDATE SET marked_at = now();
    END IF;
    DELETE FROM review_judged WHERE match_id = OLD.id;
    RETURN NULL;
END;
$fn$;

DROP TRIGGER IF EXISTS trg_review_eligibility_update ON matches;
CREATE TRIGGER trg_review_eligibility_update
    AFTER UPDATE ON matches
    FOR EACH ROW
    WHEN (OLD.* IS DISTINCT FROM NEW.*)
    EXECUTE FUNCTION review_eligibility_edit();

DROP TRIGGER IF EXISTS trg_review_eligibility_delete ON matches;
CREATE TRIGGER trg_review_eligibility_delete
    AFTER DELETE ON matches
    FOR EACH ROW
    EXECUTE FUNCTION review_eligibility_edit();

COMMIT;
