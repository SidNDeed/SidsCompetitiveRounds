-- 446_review_judged.sql
--
-- WHAT. Two tables of the sitting pass (seat_evidence).
--
-- review_judged, the receipts: one row per (rule set revision, sitting rule,
-- game) for each game that rule's own population admitted, in its final
-- state, in a pass where that rule ran to the end over the game's sitting
-- (seat_evidence.sitting_pass writes them inside the rule's own savepoint,
-- with its findings). The cheat page counts a sitting check's judged games
-- from its own receipts under the loaded revision (admin_cheat_page); it no
-- longer reads review_seen.seen_at.
--
-- review_rev_order: one row per revision that has held the sitting cursor
-- under the api of this build, retired_at set once another revision took the
-- cursor. A worker whose revision is retired changes nothing: it never resets
-- the cursor and never deletes a receipt (seat_evidence._mark_dirty).
--
-- Both tables start empty. The first pass of the new api finds no row of its
-- revision in review_rev_order, and so takes the cursor as for a new
-- revision: it empties review_seen, and every eligible game is folded again
-- and its sitting judged under that revision, with receipts. A sitting the
-- previous api cleared while this file was applied before the new api is
-- therefore judged again by the new api's first passes.
--
-- No foreign key: the rows name games the way review_seen does. Receipts
-- leave with their revision (the pass deletes other revisions' rows when it
-- takes the cursor), once their game is gone, or once it ended outside both
-- the revision's widest window and the cheat page's widest window.
--
-- ORDER: apply this file, then deploy the api that writes and reads it. The
-- previous api never names either table. Drain the previous api's workers
-- before the new api starts: a previous worker still running can move the
-- cursor back to its own revision; the new api's next pass then takes it
-- again, as above.
--
-- FORM: BEGIN, the four SET LOCAL lines, three IF NOT EXISTS statements,
-- COMMIT. A second run changes nothing.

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
CREATE TABLE IF NOT EXISTS review_rev_order (
    rules_rev   VARCHAR(16) NOT NULL,
    took_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    retired_at  TIMESTAMPTZ NULL,
    CONSTRAINT review_rev_order_pk PRIMARY KEY (rules_rev)
);

COMMIT;
