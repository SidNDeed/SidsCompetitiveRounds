-- 520_blocks_strict.sql
-- The stricter count of successful blocks and its presses, in columns of their own.
--
-- WHAT. Eight nullable columns, in pairs: a count, and the presses that count is
-- counted against. On `matches` p1_ and p2_blocks_strict with p1_ and
-- p2_blocks_strict_presses; on `team_match_telemetry` and `ffa_match_players`
-- blocks_strict with blocks_strict_presses. Each number is stored as it came:
-- nothing compares the two of a pair. On `matches` the numbers of the player
-- who did not report are NULL unless that player's game published them. The
-- columns stand beside those of the older counts, which
-- this file does not touch. NULL means that nobody counted this way; it is
-- never written as 0. No default and no backfill: no older report carries it.
--
-- DEPLOY ORDER: THIS FILE FIRST, then the api. The api names the columns in
-- every INSERT into the three tables and in each whole-row read of `matches`,
-- so until they exist an api that knows them fails on those reads, on every
-- 1v1 and FFA report and on every 2v2 report with telemetry. The standby gets
-- them by replication: its api waits until it has. The api before this one
-- runs with and without them; its FFA history reads fmp.*, so that read can
-- fail once in each api process after the change (a stale prepared statement).
--
-- THREE TRANSACTIONS, one for each table, so that no more than one of the
-- three tables is locked at a time. If one is refused by its lock_timeout, the
-- ones before it stay done, which harms nothing: run the whole file again.
--
-- RE-RUNS. Safe to run twice. The columns are looked up in the catalog first,
-- so a second run issues no ALTER and takes no lock on the tables. The
-- post-check refuses a column of the same name and another shape.
--
-- LOCKS. The first run takes ACCESS EXCLUSIVE on each table in turn. While it
-- is held every statement on that table waits, reads too. The columns are
-- nullable with no default, so no row is rewritten and no row is read: only
-- the catalog changes. lock_timeout bounds the WAIT for the lock (5 s;
-- statements that arrive behind the waiting ALTER wait with it). The hold
-- bound before each COMMIT is statement plus idle: 25 s + 5 s = 30 s.
-- THE COMMIT. PostgreSQL disables the statement timer before it commits, so
-- the COMMIT's own local write is outside every timeout above.
-- synchronous_commit = local keeps that work local: it never waits for a
-- standby's confirmation.
-- The standby replays each lock: its reads of that table wait for the replay,
-- and a long read there can be cancelled by it.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $m520_m$
DECLARE
  want CONSTANT text[] := ARRAY['p1_blocks_strict', 'p2_blocks_strict',
                                'p1_blocks_strict_presses', 'p2_blocks_strict_presses'];
  tbl regclass := to_regclass(format('%I.matches', current_schema()));
  have int;
  bad text;
BEGIN
  IF tbl IS NULL THEN
    RAISE EXCEPTION '520: no table matches in schema %', current_schema();
  END IF;

  SELECT count(*) INTO have
    FROM pg_attribute a
   WHERE a.attrelid = tbl AND a.attname = ANY(want) AND NOT a.attisdropped;
  IF have < cardinality(want) THEN
    ALTER TABLE matches
      ADD COLUMN IF NOT EXISTS p1_blocks_strict INTEGER,
      ADD COLUMN IF NOT EXISTS p2_blocks_strict INTEGER,
      ADD COLUMN IF NOT EXISTS p1_blocks_strict_presses INTEGER,
      ADD COLUMN IF NOT EXISTS p2_blocks_strict_presses INTEGER;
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
      OR format_type(a.atttypid, a.atttypmod) <> 'integer';
  IF bad IS NOT NULL THEN
    RAISE EXCEPTION '520: matches has the wrong shape: %', bad;
  END IF;
END $m520_m$;

COMMIT;

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $m520_t$
DECLARE
  want CONSTANT text[] := ARRAY['blocks_strict', 'blocks_strict_presses'];
  tbl regclass := to_regclass(format('%I.team_match_telemetry', current_schema()));
  have int;
  bad text;
BEGIN
  IF tbl IS NULL THEN
    RAISE EXCEPTION '520: no table team_match_telemetry in schema %', current_schema();
  END IF;

  SELECT count(*) INTO have
    FROM pg_attribute a
   WHERE a.attrelid = tbl AND a.attname = ANY(want) AND NOT a.attisdropped;
  IF have < cardinality(want) THEN
    ALTER TABLE team_match_telemetry
      ADD COLUMN IF NOT EXISTS blocks_strict INTEGER,
      ADD COLUMN IF NOT EXISTS blocks_strict_presses INTEGER;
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
      OR format_type(a.atttypid, a.atttypmod) <> 'integer';
  IF bad IS NOT NULL THEN
    RAISE EXCEPTION '520: team_match_telemetry has the wrong shape: %', bad;
  END IF;
END $m520_t$;

COMMIT;

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $m520_f$
DECLARE
  want CONSTANT text[] := ARRAY['blocks_strict', 'blocks_strict_presses'];
  tbl regclass := to_regclass(format('%I.ffa_match_players', current_schema()));
  have int;
  bad text;
BEGIN
  IF tbl IS NULL THEN
    RAISE EXCEPTION '520: no table ffa_match_players in schema %', current_schema();
  END IF;

  SELECT count(*) INTO have
    FROM pg_attribute a
   WHERE a.attrelid = tbl AND a.attname = ANY(want) AND NOT a.attisdropped;
  IF have < cardinality(want) THEN
    ALTER TABLE ffa_match_players
      ADD COLUMN IF NOT EXISTS blocks_strict INTEGER,
      ADD COLUMN IF NOT EXISTS blocks_strict_presses INTEGER;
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
      OR format_type(a.atttypid, a.atttypmod) <> 'integer';
  IF bad IS NOT NULL THEN
    RAISE EXCEPTION '520: ffa_match_players has the wrong shape: %', bad;
  END IF;
END $m520_f$;

COMMIT;
