-- 489_matches_ranked_no_series_index.sql
--
-- WHAT. One partial index on `matches`, idx_matches_ranked_no_series, over the
-- ranked games that carry no series. It answers one question: is there any
-- such game? No column, row or standing index is changed, and nothing reads
-- the index by name. The `Match` model declares it beside the others
-- (backend/api/models.py, `Match.__table_args__`), so a schema built from the
-- model carries it too.
--
-- WHY. Five statements of the api count such games for the 1v1 board: the
-- podium, the leaderboard's page, the leaderboard's total, the player page's
-- 1v1 standing, and the board of the player cards. Each joins every player to
-- every game to find them. On the primary on 22 Dec 2026 there was not one
-- among 26,543 games. Each statement now asks the question first, in the WHERE
-- of the part that holds the join:
--
--   WHERE ((SELECT id FROM matches WHERE is_ranked AND series_id IS NULL
--             ORDER BY id LIMIT 1) IS NOT NULL)
--
-- It names no column of the join, so the server answers it once, before the
-- join, and does not run the join when the answer is no. With the answer no,
-- the part has no rows, and every reader of it takes a missing row as zero,
-- which is what the join gave. With one such game the join runs as before.
--
-- Its form is chosen for the planner. A bare WHERE EXISTS (...) may be planned
-- as one more join. And the planner multiplies the share of ranked games by
-- the share of games without a series, so it expects thousands of these games;
-- without the ORDER BY it may then read the table from its start to meet the
-- first one soon, and read all of it, because there is none. In the order of
-- id this index gives the first one without a sort.
--
-- DEPLOY ORDER: THIS FILE FIRST, THE API SECOND. The api's answers are the same
-- without the index; without it the question reads `matches` whole, once for
-- each statement. An api of before runs as it did with the index in place.
-- Rollback: rollback_489_matches_ranked_no_series_index.sql.
--
-- LOCKS. The index is built CONCURRENTLY, which must stand outside a
-- transaction block, so the statement is above BEGIN and this file must be run
-- statement by statement (psql -f, or psql reading it on stdin; not
-- --single-transaction, and not as one multi-statement string). Reads of
-- `matches` and game reports continue while it builds. It waits for the
-- transactions that were open when it started, so it is not run while a dump
-- of the database is being taken.
--
-- RE-RUNS. IF NOT EXISTS: a second run finds the name and builds nothing.
--
-- A BUILD THAT FAILED OR WAS STOPPED leaves the index in place and marked not
-- valid, and IF NOT EXISTS then passes over it. The check below refuses such an
-- index, and one of the same name with another definition. The way out of both
-- is the rollback file, then this file again.

CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_matches_ranked_no_series
    ON matches (id) WHERE is_ranked AND series_id IS NULL;

BEGIN;
SET LOCAL lock_timeout = '5s';

DO $m489check$
DECLARE
  matching integer;
BEGIN
  SELECT count(*) INTO matching
    FROM pg_index i
    JOIN pg_class ci ON ci.oid = i.indexrelid
    JOIN pg_class t ON t.oid = i.indrelid
    JOIN pg_namespace n ON n.oid = ci.relnamespace
   WHERE n.nspname = current_schema()
     AND ci.relname = 'idx_matches_ranked_no_series'
     AND t.relname = 'matches'
     AND NOT i.indisunique
     AND i.indisvalid
     AND substr(pg_get_indexdef(i.indexrelid),
                strpos(pg_get_indexdef(i.indexrelid), ' USING ') + 7)
         = 'btree (id) WHERE (is_ranked AND (series_id IS NULL))';
  IF matching <> 1 THEN
    RAISE EXCEPTION '489: idx_matches_ranked_no_series is missing, not valid, or differs from this file';
  END IF;
END $m489check$;

COMMIT;
