-- 432: activity_hourly (ADMIN-OVERVIEW-1) -- how many players were online and
-- searching, hour by hour.
--
--   activity_hourly   NEW table, one row per whole UTC hour a reading was
--                     taken in: the hour (the primary key), the largest
--                     number of players online and the largest number of
--                     players searching in the four queues together that any
--                     reading of that hour saw, and updated_at, the last
--                     reading. Counts alone: no row names an account.
--
-- Written by one loop of the api on the primary (admin_overview.activity_loop:
-- a reading a minute; rows older than 400 days are removed by the same loop),
-- read by GET /api/v1/admin/overview.
--
-- DEPLOY ORDER: THIS FILE FIRST, then the api. The api's overview answers 503
-- while the table is missing. Safe to apply twice: the table is made only when
-- it is missing, and either way these are checked: its columns (name, type,
-- NOT NULL), the default of updated_at, and its primary key (hour alone, not
-- deferrable). A table of the name that differs in any of these is refused,
-- and nothing is applied. Not checked: another constraint, an index, a
-- trigger, a rule, and the kind of the relation. Rollback:
-- rollback_432_activity_hourly.sql, after the code is rolled back.
--
-- BOUNDS, set right after BEGIN (learning #1072): lock_timeout ends any single
-- lock WAIT at 5 s (it applies per acquisition, so it bounds each wait, not
-- their sum); statement_timeout gives EACH top-level statement its own 25 s;
-- and idle_in_transaction_session_timeout ends the session, and the server
-- rolls the transaction back, when the runner stops for 5 s between
-- statements. The statement and idle budgets are separate and PostgreSQL 16
-- has no transaction_timeout, so the longest this file can hold its locks
-- before its COMMIT is their SUM, 30 s in all. The sum holds only because ALL
-- the work below is ONE statement, a single DO block whose inner statements
-- share its 25 s. Any timeout that fires aborts the whole file with nothing
-- committed.
-- THE COMMIT. PostgreSQL disables the statement timer before it commits, so
-- the COMMIT's own work is outside every timeout above, and the locks are held
-- until it ends. The fourth line, synchronous_commit = local, keeps that work
-- LOCAL: it never waits for a standby's confirmation, whatever
-- synchronous_standby_names says now or later.
-- BOUNDED: everything before COMMIT, each lock wait (5 s, inside the DO
-- block's 25 s) and the hold up to COMMIT (statement 25 s + idle 5 s = 30 s).
-- NOT BOUNDED: the COMMIT's local completion (the WAL flush and the
-- transaction-status write), which no PostgreSQL setting bounds. The hold is
-- therefore 30 s plus the COMMIT's local completion.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

-- ALL the work is this one statement (see BOUNDS): the table when it is
-- missing, its comment, then the checks: its columns (name, type, NOT NULL),
-- the default of updated_at, and its primary key (hour alone, not
-- deferrable: the loop's ON CONFLICT (hour) cannot use a deferrable key).
-- Not checked: another constraint, an index, a trigger, a rule, and the kind
-- of the relation.
DO $p432$
DECLARE
  rel regclass;
  want text[] := ARRAY['hour:timestamp with time zone:t', 'online:integer:t',
                       'queue:integer:t', 'updated_at:timestamp with time zone:t'];
  got text[];
  dflt text;
BEGIN
  CREATE TABLE IF NOT EXISTS activity_hourly (
      hour       TIMESTAMPTZ PRIMARY KEY,
      online     INTEGER NOT NULL,
      queue      INTEGER NOT NULL,
      updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
  );
  COMMENT ON TABLE activity_hourly IS 'One row per whole UTC hour: the largest reading of players online and of players searching (migration 432). Counts alone.';
  rel := to_regclass(format('%I.activity_hourly', current_schema()));
  IF rel IS NULL THEN
    RAISE EXCEPTION '432: activity_hourly does not exist after its CREATE TABLE';
  END IF;
  SELECT array_agg(a.attname || ':' || format_type(a.atttypid, a.atttypmod) || ':'
                   || CASE WHEN a.attnotnull THEN 't' ELSE 'f' END ORDER BY a.attnum) INTO got
    FROM pg_attribute a
   WHERE a.attrelid = rel AND a.attnum > 0 AND NOT a.attisdropped;
  IF got IS DISTINCT FROM want THEN
    RAISE EXCEPTION '432: activity_hourly has the columns %, not %', got, want;
  END IF;
  SELECT pg_get_expr(d.adbin, d.adrelid) INTO dflt
    FROM pg_attrdef d
    JOIN pg_attribute a ON a.attrelid = d.adrelid AND a.attnum = d.adnum
   WHERE d.adrelid = rel AND a.attname = 'updated_at';
  IF dflt IS DISTINCT FROM 'now()' THEN
    RAISE EXCEPTION '432: the default of activity_hourly.updated_at is %, not now()', COALESCE(dflt, 'none');
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_index i
                  WHERE i.indrelid = rel AND i.indisprimary AND i.indnkeyatts = 1
                    AND i.indkey[0] = (SELECT a.attnum FROM pg_attribute a
                                        WHERE a.attrelid = rel AND a.attname = 'hour')) THEN
    RAISE EXCEPTION '432: the primary key of activity_hourly is not hour';
  END IF;
  IF EXISTS (SELECT 1 FROM pg_constraint c
              WHERE c.conrelid = rel AND c.contype = 'p' AND c.condeferrable)
     OR EXISTS (SELECT 1 FROM pg_index i
                 WHERE i.indrelid = rel AND i.indisprimary AND NOT i.indimmediate) THEN
    RAISE EXCEPTION '432: the primary key of activity_hourly is deferrable';
  END IF;
END $p432$;

COMMIT;
