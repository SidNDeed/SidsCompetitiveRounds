-- 496_tournament_matches_stuck_posted_at.sql
--
-- WHAT. One nullable column, no default, no index, no data:
--   tournament_matches.stuck_posted_at: when the staff channel was told that
--   this match's series has ended and the bracket did not move. The api writes
--   it together with that post, in one savepoint, so a match is posted once,
--   also after a restart. NULL on every row there is: a match that is stuck
--   when the api of this build starts is posted at its first tick.
--
-- DEPLOY ORDER: THIS FILE FIRST (learning #477), alone, on the primary, and
-- seen on the standby, before the api that names the column; the ORM of that
-- api reads it with every match. An earlier api never names it and runs
-- unchanged on this schema. Rollback:
-- rollback_496_tournament_matches_stuck_posted_at.sql, only after that api
-- is gone from both boxes.
--
-- LOCKS. The ALTER takes tournament_matches' ACCESS EXCLUSIVE lock for a
-- catalog change that rewrites no row; a wait ends at lock_timeout (5 s) and
-- rolls the whole file back.
--
-- FORM (learning #1072): BEGIN, the four SET LOCAL lines, one statement,
-- COMMIT. IF NOT EXISTS: a second run changes nothing. synchronous_commit =
-- local: the COMMIT waits for no standby.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

ALTER TABLE tournament_matches ADD COLUMN IF NOT EXISTS stuck_posted_at TIMESTAMPTZ NULL;

COMMIT;
