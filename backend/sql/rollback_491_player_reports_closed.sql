-- rollback_491_player_reports_closed.sql
--
-- WHAT. Takes migration 491 back: the row player_reports_accept of
-- runtime_settings goes from '0' to '1', and THE PLAYER REPORT FORM IS OPEN
-- again from this file's commit on. It is therefore no routine step of a code
-- rollback: the form is meant to open only with migration 492.
--
-- DATA ONLY. One statement, in 491's form. A second run writes nothing, and
-- so does a run without the row or with another value. The file cannot tell
-- 491's '0' from a '0' that a person wrote: both become '1'.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

UPDATE runtime_settings SET value = '1', updated_at = now()
 WHERE key = 'player_reports_accept' AND value = '0';

COMMIT;
