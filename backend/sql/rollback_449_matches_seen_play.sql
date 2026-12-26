-- rollback_449_matches_seen_play.sql
-- Takes the ten columns of migration 449 off `matches`. The stored values are
-- lost; no other column or row changes.
--
-- DEPLOY ORDER: THE API FIRST, on both boxes, back to a build that does not
-- know the columns; then this file. NOT a release-train migration.
--
-- RE-RUNS. Safe to run twice: the columns are looked up in the catalog first,
-- so a second run issues no ALTER and takes no lock on `matches`.
--
-- LOCKS. The first run takes ACCESS EXCLUSIVE on `matches`; while it is held
-- every read and write of `matches` waits. Dropping a column changes the
-- catalog only and rewrites no row. lock_timeout bounds the wait for the lock
-- (5 s). The hold bound before COMMIT: statement 25 s + idle 5 s = 30 s.
-- THE COMMIT. PostgreSQL disables the statement timer before it commits;
-- synchronous_commit = local keeps the COMMIT local, so it never waits for a
-- standby's confirmation.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $r449$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_attribute a
              WHERE a.attrelid = to_regclass(format('%I.matches', current_schema()))
                AND a.attname IN ('p1_seen_bullets_fired', 'p1_seen_bullets_hit',
                                  'p1_seen_blocks_activated', 'p1_seen_blocks_successful',
                                  'p1_seen_blocks_about',
                                  'p2_seen_bullets_fired', 'p2_seen_bullets_hit',
                                  'p2_seen_blocks_activated', 'p2_seen_blocks_successful',
                                  'p2_seen_blocks_about')
                AND NOT a.attisdropped) THEN
    ALTER TABLE matches
      DROP COLUMN IF EXISTS p1_seen_bullets_fired,
      DROP COLUMN IF EXISTS p1_seen_bullets_hit,
      DROP COLUMN IF EXISTS p1_seen_blocks_activated,
      DROP COLUMN IF EXISTS p1_seen_blocks_successful,
      DROP COLUMN IF EXISTS p1_seen_blocks_about,
      DROP COLUMN IF EXISTS p2_seen_bullets_fired,
      DROP COLUMN IF EXISTS p2_seen_bullets_hit,
      DROP COLUMN IF EXISTS p2_seen_blocks_activated,
      DROP COLUMN IF EXISTS p2_seen_blocks_successful,
      DROP COLUMN IF EXISTS p2_seen_blocks_about;
  END IF;
END $r449$;

COMMIT;
