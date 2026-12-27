-- rollback_441_game_points.sql
--
-- WHAT. Reverses migration 441: drops the six *_game_points columns and
-- clears the six comments 441 put on the old *_points_total columns (none of
-- them had a comment before 441: `git grep -n -i 'COMMENT ON COLUMN'` over
-- backend/sql at c1a6ba97 names none of the six).
--
-- ORDER: the api goes first. Deploy the previous api, which never names the
-- new columns, and then apply this file. An api of 441's build is never run
-- on a schema without them: its ingest writers and the session report's
-- _REPORT_*_SQL statements name them, and the report route would fail on an
-- undefined column (the health probe's session_report word reads 0 then).
--
-- What this loses: every recorded game points total. Those games' session
-- reports go back to "Not recorded" (2v2, 1v2) or to the 1v1 count derived
-- from point_timeline, as before 441.
--
-- FORM: BEGIN, the four SET LOCAL lines of 441, three IF EXISTS statements,
-- six COMMENT ... IS NULL, COMMIT. A second run drops nothing. Each DROP
-- COLUMN takes its table's ACCESS EXCLUSIVE lock for a catalog-only change;
-- lock_timeout bounds each wait at 5 s, and past it the file rolls back with
-- nothing changed.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

ALTER TABLE matches
    DROP COLUMN IF EXISTS p1_game_points,
    DROP COLUMN IF EXISTS p2_game_points;

ALTER TABLE team_matches
    DROP COLUMN IF EXISTS t1_game_points,
    DROP COLUMN IF EXISTS t2_game_points;

ALTER TABLE ovt_matches
    DROP COLUMN IF EXISTS solo_game_points,
    DROP COLUMN IF EXISTS duo_game_points;

COMMENT ON COLUMN matches.p1_points_total IS NULL;
COMMENT ON COLUMN matches.p2_points_total IS NULL;
COMMENT ON COLUMN team_matches.t1_points_total IS NULL;
COMMENT ON COLUMN team_matches.t2_points_total IS NULL;
COMMENT ON COLUMN ovt_matches.solo_points_total IS NULL;
COMMENT ON COLUMN ovt_matches.duo_points_total IS NULL;

COMMIT;
