-- rollback_437_qclose_in_match_hold.sql
--
-- WHAT. Takes migration 437's four columns off again:
-- ffa_lobbies.last_in_match_at, team_series.last_in_match_at,
-- ovt_series.last_in_match_at and ranked_series.live_points_at. The stored
-- ping times go with them; nothing else is touched. A second run drops
-- nothing.
--
-- ORDER. Run only after the api that names these columns is gone from both
-- boxes: that api's closers and writers read and write them, and each such
-- statement fails while a column is missing.
--
-- LOCKS. Each DROP COLUMN takes its table's ACCESS EXCLUSIVE lock for the
-- catalog change, in 437's order; a wait for any of them ends at
-- lock_timeout and rolls the whole file back.
--
-- FORM (learning #1072): BEGIN, the four SET LOCAL lines of 437, ONE DO
-- block, COMMIT. The hold bound before COMMIT is statement 25 s + idle 5 s =
-- 30 s. PostgreSQL disables the statement timer before it commits, so the
-- COMMIT's own wait is outside those settings; synchronous_commit = local
-- keeps that COMMIT local, so it never waits for a standby's confirmation.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $qclose437r$
BEGIN
    ALTER TABLE ffa_lobbies DROP COLUMN IF EXISTS last_in_match_at;
    ALTER TABLE team_series DROP COLUMN IF EXISTS last_in_match_at;
    ALTER TABLE ovt_series DROP COLUMN IF EXISTS last_in_match_at;
    ALTER TABLE ranked_series DROP COLUMN IF EXISTS live_points_at;
END $qclose437r$;

COMMIT;
