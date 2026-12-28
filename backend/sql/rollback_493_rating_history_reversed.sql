-- rollback_493_rating_history_reversed.sql
--
-- WHAT. Reverses migration 493: drops rating_history.reversed_at.
--
-- ORDER: the api goes first. Deploy an api that never names the column, then
-- apply this file: 493's api reads it in every player's graph.
--
-- NOT NEEDED TO GO BACK. The column is nullable and the older api runs with
-- it, so taking the api back is enough; this file only tidies.
--
-- What it loses: which points were taken back. The points stand in the graph
-- again; ratings and peaks are not touched. The marks can be worked out again
-- from the series themselves (completed, void, by an admin's reason).
--
-- FORM: BEGIN, SET LOCAL lines, one IF EXISTS statement, COMMIT.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';

ALTER TABLE rating_history DROP COLUMN IF EXISTS reversed_at;

COMMIT;
