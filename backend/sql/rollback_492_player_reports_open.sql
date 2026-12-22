-- rollback_492_player_reports_open.sql
--
-- WHAT. Takes migration 492 back: the row player_reports_accept of
-- runtime_settings goes from '1' to '0', and the player report form is closed
-- again from this file's commit on. Reports that were filed stay.
--
-- DATA ONLY. One statement, in 492's form. A second run writes nothing, and
-- so does a run without the row or with another value. The file cannot tell
-- 492's '1' from 407's or a person's: each becomes '0'.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

UPDATE runtime_settings SET value = '0', updated_at = now()
 WHERE key = 'player_reports_accept' AND value = '1';

COMMIT;
