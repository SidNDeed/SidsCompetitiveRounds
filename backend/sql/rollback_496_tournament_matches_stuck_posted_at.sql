-- rollback_496_tournament_matches_stuck_posted_at.sql
--
-- Takes away what 496 made. ONLY after the api that names the column is
-- gone from both boxes. What is lost: which stuck matches the staff channel was
-- told of; an api of that build would post them once more.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

ALTER TABLE tournament_matches DROP COLUMN IF EXISTS stuck_posted_at;

COMMIT;
