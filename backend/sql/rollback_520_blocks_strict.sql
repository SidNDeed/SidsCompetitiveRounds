-- rollback_520_blocks_strict.sql
-- Takes the eight columns of migration 520 off `matches`,
-- `team_match_telemetry` and `ffa_match_players`. The stored values are lost;
-- no other column or row changes.
--
-- DEPLOY ORDER: THE API FIRST, on both boxes, the primary and then the standby,
-- back to a build that does not know the columns; then this file. NOT a
-- release-train migration.
--
-- Until the standby follows, some minutes later, it can still state the words of
-- the newer build. In those minutes the primary drops the stricter counts, and it
-- refuses a seat record with a null `obs`, and a combat record with the newest
-- caps if the older build does not know them. No match result, rating or gold
-- rests on either.
--
-- THREE TRANSACTIONS, one for each table, as in the migration: if one is
-- refused by its lock_timeout, run the whole file again.
--
-- RE-RUNS. Safe to run twice: the columns are looked up in the catalog first,
-- so a second run issues no ALTER and takes no lock on the tables.
--
-- LOCKS. The first run takes ACCESS EXCLUSIVE on each table in turn; while it
-- is held every read and write of that table waits. Dropping a column changes
-- the catalog only and rewrites no row. lock_timeout bounds the wait for the
-- lock (5 s). The hold bound before each COMMIT: statement 25 s + idle 5 s =
-- 30 s. THE COMMIT. PostgreSQL disables the statement timer before it commits;
-- synchronous_commit = local keeps the COMMIT local, so it never waits for a
-- standby's confirmation.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $r520_m$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_attribute a
              WHERE a.attrelid = to_regclass(format('%I.matches', current_schema()))
                AND a.attname IN ('p1_blocks_strict', 'p2_blocks_strict',
                                  'p1_blocks_strict_presses', 'p2_blocks_strict_presses')
                AND NOT a.attisdropped) THEN
    ALTER TABLE matches
      DROP COLUMN IF EXISTS p1_blocks_strict,
      DROP COLUMN IF EXISTS p2_blocks_strict,
      DROP COLUMN IF EXISTS p1_blocks_strict_presses,
      DROP COLUMN IF EXISTS p2_blocks_strict_presses;
  END IF;
END $r520_m$;

COMMIT;

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $r520_t$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_attribute a
              WHERE a.attrelid = to_regclass(format('%I.team_match_telemetry', current_schema()))
                AND a.attname IN ('blocks_strict', 'blocks_strict_presses') AND NOT a.attisdropped) THEN
    ALTER TABLE team_match_telemetry
      DROP COLUMN IF EXISTS blocks_strict,
      DROP COLUMN IF EXISTS blocks_strict_presses;
  END IF;
END $r520_t$;

COMMIT;

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $r520_f$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_attribute a
              WHERE a.attrelid = to_regclass(format('%I.ffa_match_players', current_schema()))
                AND a.attname IN ('blocks_strict', 'blocks_strict_presses') AND NOT a.attisdropped) THEN
    ALTER TABLE ffa_match_players
      DROP COLUMN IF EXISTS blocks_strict,
      DROP COLUMN IF EXISTS blocks_strict_presses;
  END IF;
END $r520_f$;

COMMIT;
