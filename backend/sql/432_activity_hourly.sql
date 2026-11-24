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
-- it is missing and its columns are checked either way. Rollback:
-- rollback_432_activity_hourly.sql, after the code is rolled back.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';

CREATE TABLE IF NOT EXISTS activity_hourly (
    hour       TIMESTAMPTZ PRIMARY KEY,
    online     INTEGER NOT NULL,
    queue      INTEGER NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

COMMENT ON TABLE activity_hourly IS
  'One row per whole UTC hour: the largest reading of players online and of players searching '
  '(migration 432). Counts alone.';

DO $p432$
DECLARE
  rel regclass := to_regclass(format('%I.activity_hourly', current_schema()));
  want text[] := ARRAY['hour:timestamp with time zone:t', 'online:integer:t',
                       'queue:integer:t', 'updated_at:timestamp with time zone:t'];
  got text[];
BEGIN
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
  IF NOT EXISTS (SELECT 1 FROM pg_index i
                  WHERE i.indrelid = rel AND i.indisprimary AND i.indnkeyatts = 1
                    AND i.indkey[0] = (SELECT a.attnum FROM pg_attribute a
                                        WHERE a.attrelid = rel AND a.attname = 'hour')) THEN
    RAISE EXCEPTION '432: the primary key of activity_hourly is not hour';
  END IF;
END $p432$;

COMMIT;
