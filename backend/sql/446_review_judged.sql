-- 446_review_judged.sql
--
-- WHAT. The sitting checks' receipts, and the triggers that keep them true when
-- a game's eligibility is edited.
--
-- review_judged, the receipts: one row per (rule set revision, sitting rule,
-- game), written only for a SUCCESSFUL judgment of an ELIGIBLE game: inside the
-- rule's own savepoint in the sitting pass (seat_evidence._judge_rule), for each
-- game that rule's own population admitted in its final state. The cheat page
-- counts a sitting check's judged games from its own receipts under the active
-- revision.
--
-- review_edits, the queue of eligibility edits: append only, one row per old or
-- new (players, end time) of an edited game. The sitting pass (seat_evidence
-- ._take_edits, under the active revision's guard) takes the rows, keeps those
-- of games the lane has folded (review_seen), and marks the edited sitting and
-- every sitting of its two players inside the revision's widest window (the
-- comparison sittings whose baseline the game is part of) for judging. That
-- widening reads the revision's window, so it runs in the worker, never in a
-- match write. While no worker runs, the rows wait.
--
-- review_eligibility_edit, run AFTER UPDATE OF the eligibility columns (only
-- when one of them changed: the WHEN clause) and AFTER DELETE on matches. The
-- eligibility columns are every matches column the fold or a sitting statement
-- reads (the population, the floors and the measures; a test derives the set
-- from review_measures and seat_evidence and compares). A settle (the winner,
-- the rounds) or an xp write changes none of them and fires nothing; a rating
-- is written on ranked_series, which has no trigger here. In the edit's own
-- transaction the function runs two statements and nothing else:
--   1. it deletes the game's receipts (review_judged by match_id, its index),
--      under every revision, passing over a receipt a judging batch holds at
--      that moment (SKIP LOCKED);
--   2. it appends the game's old and new values to review_edits.
-- It reads no setting, computes nothing from the values, and names only the two
-- tables this file creates. Neither statement waits for a judging batch: the
-- delete passes over what a batch holds, and the append has no key an edit
-- could collide on.
-- A batch that read the game before the edit committed may still commit a
-- receipt or a finding from the older values, or keep the receipt the delete
-- passed over; the queued row makes a later pass judge that sitting again and
-- correct both.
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
-- FORM: BEGIN, the four SET LOCAL lines, the IF NOT EXISTS tables and
-- index, CREATE OR REPLACE FUNCTION, the two triggers (each dropped if present,
-- then created), COMMIT. A second run changes nothing.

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

CREATE TABLE IF NOT EXISTS review_edits (
    id          BIGSERIAL   PRIMARY KEY,
    match_id    UUID        NULL,
    player1_id  UUID        NULL,
    player2_id  UUID        NULL,
    ended_at    TIMESTAMPTZ NULL
);

CREATE OR REPLACE FUNCTION review_eligibility_edit() RETURNS trigger
LANGUAGE plpgsql AS $fn$
BEGIN
    DELETE FROM review_judged j USING (
        SELECT rules_rev, rule_id, match_id FROM review_judged WHERE match_id = OLD.id FOR UPDATE SKIP LOCKED) x
     WHERE j.match_id = x.match_id AND j.rules_rev = x.rules_rev AND j.rule_id = x.rule_id;
    IF TG_OP = 'UPDATE' THEN
        INSERT INTO review_edits (match_id, player1_id, player2_id, ended_at)
        VALUES (OLD.id, OLD.player1_id, OLD.player2_id, OLD.ended_at),
               (OLD.id, NEW.player1_id, NEW.player2_id, NEW.ended_at);
    ELSE
        INSERT INTO review_edits (match_id, player1_id, player2_id, ended_at)
        VALUES (OLD.id, OLD.player1_id, OLD.player2_id, OLD.ended_at);
    END IF;
    RETURN NULL;
END;
$fn$;

DROP TRIGGER IF EXISTS trg_review_eligibility_update ON matches;
CREATE TRIGGER trg_review_eligibility_update
    AFTER UPDATE OF player1_id, player2_id, ended_at, created_at, is_ranked, invalidated_at, series_id,
                    reported_by, duration_seconds, match_duration,
                    p1_bullets_fired, p2_bullets_fired, p1_bullets_hit, p2_bullets_hit,
                    p1_blocks_activated, p2_blocks_activated, p1_blocks_successful, p2_blocks_successful,
                    p1_ping_avg, p2_ping_avg, p1_obs_batches, p2_obs_batches
    ON matches
    FOR EACH ROW
    WHEN ((OLD.player1_id, OLD.player2_id, OLD.ended_at, OLD.created_at, OLD.is_ranked, OLD.invalidated_at,
           OLD.series_id, OLD.reported_by, OLD.duration_seconds, OLD.match_duration,
           OLD.p1_bullets_fired, OLD.p2_bullets_fired, OLD.p1_bullets_hit, OLD.p2_bullets_hit,
           OLD.p1_blocks_activated, OLD.p2_blocks_activated, OLD.p1_blocks_successful, OLD.p2_blocks_successful,
           OLD.p1_ping_avg, OLD.p2_ping_avg, OLD.p1_obs_batches, OLD.p2_obs_batches)
          IS DISTINCT FROM
          (NEW.player1_id, NEW.player2_id, NEW.ended_at, NEW.created_at, NEW.is_ranked, NEW.invalidated_at,
           NEW.series_id, NEW.reported_by, NEW.duration_seconds, NEW.match_duration,
           NEW.p1_bullets_fired, NEW.p2_bullets_fired, NEW.p1_bullets_hit, NEW.p2_bullets_hit,
           NEW.p1_blocks_activated, NEW.p2_blocks_activated, NEW.p1_blocks_successful, NEW.p2_blocks_successful,
           NEW.p1_ping_avg, NEW.p2_ping_avg, NEW.p1_obs_batches, NEW.p2_obs_batches))
    EXECUTE FUNCTION review_eligibility_edit();

DROP TRIGGER IF EXISTS trg_review_eligibility_delete ON matches;
CREATE TRIGGER trg_review_eligibility_delete
    AFTER DELETE ON matches
    FOR EACH ROW
    EXECUTE FUNCTION review_eligibility_edit();

COMMIT;
