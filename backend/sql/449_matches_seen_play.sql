-- 449_matches_seen_play.sql
-- What one player's game counted about the other player (R-009).
--
-- WHAT. Ten nullable columns on `matches`, five per side: shots, hits, blocks
-- used and blocks that absorbed something, as counted by the OTHER player's
-- game, and whether the block count can hold blocks the player did not press.
-- They are written on the side of the player who did NOT send the report, and
-- only the session report reads them. NULL means nobody counted; it is never
-- written as 0. No backfill: no older report carries these values.
--
-- DEPLOY ORDER: THIS FILE FIRST, then the api. The api names every column of
-- `matches` in each INSERT and in each whole-row read, so an api that knows
-- the columns fails on every match report and on the session report until they
-- exist. The standby gets them by replication: its api waits until it has.
--
-- RE-RUNS. Safe to run twice. The columns are looked up in the catalog first,
-- so a second run issues no ALTER and takes no lock on `matches`. The
-- post-check refuses a column of the same name and another type.
--
-- LOCKS. The first run takes ACCESS EXCLUSIVE on `matches`, a live table.
-- While it is held EVERY statement on `matches` waits, reads too: match
-- reports, histories, the session report, leaderboards and the evidence reads.
-- The columns are nullable with no default, so no row is rewritten and no row
-- is read: only the catalog changes. lock_timeout bounds the WAIT for the
-- lock (5 s; statements that arrive behind the waiting ALTER wait with it).
-- The hold bound before COMMIT is statement plus idle, two separate budgets
-- (PostgreSQL 16 has no transaction_timeout): statement 25 s + idle 5 s = 30 s.
-- THE COMMIT. PostgreSQL disables the statement timer before it commits, so
-- the COMMIT's own local write is outside every timeout above.
-- synchronous_commit = local keeps that work local: it never waits for a
-- standby's confirmation.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $m449$
DECLARE
  want CONSTANT text[] := ARRAY[
    'p1_seen_bullets_fired', 'p1_seen_bullets_hit',
    'p1_seen_blocks_activated', 'p1_seen_blocks_successful', 'p1_seen_blocks_about',
    'p2_seen_bullets_fired', 'p2_seen_bullets_hit',
    'p2_seen_blocks_activated', 'p2_seen_blocks_successful', 'p2_seen_blocks_about'];
  tbl regclass := to_regclass(format('%I.matches', current_schema()));
  have int;
  bad text;
BEGIN
  IF tbl IS NULL THEN
    RAISE EXCEPTION '449: no table matches in schema %', current_schema();
  END IF;

  SELECT count(*) INTO have
    FROM pg_attribute a
   WHERE a.attrelid = tbl AND a.attname = ANY(want) AND NOT a.attisdropped;
  IF have < cardinality(want) THEN
    ALTER TABLE matches
      ADD COLUMN IF NOT EXISTS p1_seen_bullets_fired INTEGER,
      ADD COLUMN IF NOT EXISTS p1_seen_bullets_hit INTEGER,
      ADD COLUMN IF NOT EXISTS p1_seen_blocks_activated INTEGER,
      ADD COLUMN IF NOT EXISTS p1_seen_blocks_successful INTEGER,
      ADD COLUMN IF NOT EXISTS p1_seen_blocks_about BOOLEAN,
      ADD COLUMN IF NOT EXISTS p2_seen_bullets_fired INTEGER,
      ADD COLUMN IF NOT EXISTS p2_seen_bullets_hit INTEGER,
      ADD COLUMN IF NOT EXISTS p2_seen_blocks_activated INTEGER,
      ADD COLUMN IF NOT EXISTS p2_seen_blocks_successful INTEGER,
      ADD COLUMN IF NOT EXISTS p2_seen_blocks_about BOOLEAN;
  END IF;

  -- The post-check: the count above only asks whether the names exist.
  SELECT string_agg(w.name || ' is ' || coalesce(format_type(a.atttypid, a.atttypmod), 'missing')
                    || CASE WHEN a.attnotnull THEN ' not null' ELSE '' END
                    || CASE WHEN a.atthasdef THEN ' with a default' ELSE '' END, ', ' ORDER BY w.name)
    INTO bad
    FROM unnest(want) AS w(name)
    LEFT JOIN pg_attribute a
      ON a.attrelid = tbl AND a.attname = w.name AND NOT a.attisdropped
   WHERE a.attname IS NULL OR a.attnotnull OR a.atthasdef
      OR format_type(a.atttypid, a.atttypmod)
         <> CASE WHEN w.name LIKE '%about' THEN 'boolean' ELSE 'integer' END;
  IF bad IS NOT NULL THEN
    RAISE EXCEPTION '449: matches has the wrong shape: %', bad;
  END IF;
END $m449$;

COMMIT;
