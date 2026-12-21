-- rollback_446_review_judged.sql
--
-- WHAT. Reverses migration 446's triggers: drops trg_review_eligibility_update,
-- trg_review_eligibility_delete and their function review_eligibility_edit. It
-- LEAVES the table review_judged (with its key and index): the api this
-- rollback returns to may still name it (the reviewed predecessor queries it),
-- and an older api that never names it ignores it. It leaves review_edits too,
-- with any row still waiting; nothing appends to it once the triggers are
-- gone, and a later 446 finds both tables as they were. It drops no table at
-- all; a review_rev_order left by the earlier form of 446 stays too.
--
-- ORDER: the api goes first. Deploy the previous api, then apply this file.
--
-- What this loses: while it stands, an edit of a judged game no longer
-- revokes that game's receipts or marks its sittings in the edit's own
-- transaction. A later 446 restores the triggers; a revision activated after
-- that (seat_evidence.claim_active) seeds its work again and reconciles its
-- receipts before the cheat page shows them.
--
-- FORM: BEGIN, the four SET LOCAL lines of 446, two DROP TRIGGER IF EXISTS
-- statements and one DROP FUNCTION IF EXISTS, COMMIT. A second run drops
-- nothing.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DROP TRIGGER IF EXISTS trg_review_eligibility_update ON matches;
DROP TRIGGER IF EXISTS trg_review_eligibility_delete ON matches;
DROP FUNCTION IF EXISTS review_eligibility_edit();

COMMIT;
