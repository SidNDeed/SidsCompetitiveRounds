-- 446_review_judged.sql
--
-- WHAT. The sitting pass's receipts: one row per (rule set revision, sitting
-- rule, game) for each game that rule's own population admitted, in its final
-- state, in a pass where that rule ran to the end over the game's sitting
-- (seat_evidence.sitting_pass writes them inside the rule's own savepoint,
-- with its findings). The cheat page counts a sitting check's judged games
-- from its own receipts under the loaded revision (admin_cheat_page); it no
-- longer reads review_seen.seen_at.
--
-- The table starts empty. Sittings already cleared before this migration are
-- not re-judged by it: the worker's next revision change, or the next game of
-- a sitting, marks them again. Until then their games count as not judged.
--
-- No foreign key: the rows name games the way review_seen does, and leave
-- with their revision (the pass deletes other revisions' rows when the
-- cursor's revision changes) or once the game is past the revision's widest
-- window.
--
-- ORDER: apply this file, then deploy the api that writes and reads it. The
-- previous api never names the table.
--
-- FORM: BEGIN, the four SET LOCAL lines, two IF NOT EXISTS statements,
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

COMMIT;
