-- 441_game_points.sql
--
-- WHAT. POINTS-TOTAL-1: one new nullable column per side for the GAME's own
-- points total, in each of the three two-sided match tables, and a COMMENT ON
-- COLUMN for each new column and for each old *_points_total column. No data.
--
--   matches.p1_game_points, matches.p2_game_points             SMALLINT NULL
--   team_matches.t1_game_points, team_matches.t2_game_points   SMALLINT NULL
--   ovt_matches.solo_game_points, ovt_matches.duo_game_points  SMALLINT NULL
--
-- The old columns keep their meaning. They hold the LAST round's points (the
-- in-round counter at game end, lesson 1431), not the game's total, although
-- 001_schema.sql:66 called p1_points_total "total points scored across all
-- rounds". Their comments now say what they hold, the recovery rows included:
-- the four team_matches rows 077 inserted hold rounds won there, and the rows
-- 108 and 115 inserted hold 0. A new column holds the
-- points one side scored across all rounds of the game, counted by a reporting
-- seat that watched the game from 0-0. NULL means not recorded: an older
-- client, a disconnect end, a late seat, a room not at 2 points a round, or a
-- value outside 2*own_rounds..2*own_rounds+opp_rounds (the api stores NULL and
-- logs one line).
--
-- No backfill: the points of lost rounds are stored nowhere, so no past row
-- can be put right from other stored values. No CHECK: the api is the only
-- writer (test_game_points.py holds its readers and writers by class), and a
-- CHECK would scan three existing tables under ACCESS EXCLUSIVE.
--
-- DEPLOY ORDER: THIS FILE FIRST, THE API SECOND.
-- -------------------------------------------------------------------
-- The api build carrying POINTS-TOTAL-1 names the new columns in its ingest
-- writers and in the session report's _REPORT_*_SQL statements. Without this
-- file those statements fail on an undefined column, and the health probe's
-- session_report word reads 0. The previous api runs on the migrated schema
-- unchanged: it never names the new columns, and every insert it makes leaves
-- them NULL. Rollback: rollback_441_game_points.sql (the api first).
--
-- FORM (learnings #340 and #1072; as 438): BEGIN, four SET LOCAL lines, the
-- statements, the post-check block, COMMIT, so the file is one transaction
-- under any invocation. Every ADD COLUMN is IF NOT EXISTS, and a COMMENT ON
-- COLUMN sets the same text again, so a second run changes nothing.
--
-- LOCKS. Each ADD COLUMN takes its table's ACCESS EXCLUSIVE lock for a
-- catalog-only change (a nullable column with no default rewrites no row on
-- PostgreSQL 16). lock_timeout bounds each wait at 5 s, and past it the whole
-- file rolls back with nothing changed and is applied again.
--
-- HOLDING BOUND. Each statement by statement_timeout (25 s), each pause
-- between two statements by idle_in_transaction_session_timeout (5 s).
-- PostgreSQL 16 has no limit for a whole transaction, and none is claimed;
-- synchronous_commit = local keeps the COMMIT's flush on this server.
--
-- POST-CHECK. The last block reads the catalog back: the six new columns as
-- smallint, nullable and with no default, and a comment on each of the twelve
-- columns. Anything else aborts the file, naming the counts.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

ALTER TABLE matches
    ADD COLUMN IF NOT EXISTS p1_game_points SMALLINT,
    ADD COLUMN IF NOT EXISTS p2_game_points SMALLINT;

ALTER TABLE team_matches
    ADD COLUMN IF NOT EXISTS t1_game_points SMALLINT,
    ADD COLUMN IF NOT EXISTS t2_game_points SMALLINT;

ALTER TABLE ovt_matches
    ADD COLUMN IF NOT EXISTS solo_game_points SMALLINT,
    ADD COLUMN IF NOT EXISTS duo_game_points SMALLINT;

COMMENT ON COLUMN matches.p1_points_total IS
    'Player 1''s points in the LAST round of the game only (the in-round counter at game end), not the game''s total; 001_schema.sql said otherwise. The game''s total is p1_game_points (migration 441). The row migration 115 inserted holds 0 (not recorded).';
COMMENT ON COLUMN matches.p2_points_total IS
    'Player 2''s points in the LAST round of the game only (the in-round counter at game end), not the game''s total. The game''s total is p2_game_points (migration 441). The row migration 115 inserted holds 0 (not recorded).';
COMMENT ON COLUMN team_matches.t1_points_total IS
    'Team 1''s points in the LAST round of the game only (the in-round counter at game end), not the game''s total. The game''s total is t1_game_points (migration 441). Rows written by a recovery migration differ: the four rows migration 077 inserted (team series 4ea30d95-9612-4f71-a4f0-47dd4a064da3) hold team 1''s ROUNDS WON here, and the rows 108 and 115 inserted hold 0 (not recorded).';
COMMENT ON COLUMN team_matches.t2_points_total IS
    'Team 2''s points in the LAST round of the game only (the in-round counter at game end), not the game''s total. The game''s total is t2_game_points (migration 441). Rows written by a recovery migration differ: the four rows migration 077 inserted (team series 4ea30d95-9612-4f71-a4f0-47dd4a064da3) hold team 2''s ROUNDS WON here, and the rows 108 and 115 inserted hold 0 (not recorded).';
COMMENT ON COLUMN ovt_matches.solo_points_total IS
    'The solo side''s points in the LAST round of the game only (the in-round counter at game end), not the game''s total. The game''s total is solo_game_points (migration 441).';
COMMENT ON COLUMN ovt_matches.duo_points_total IS
    'The duo side''s points in the LAST round of the game only (the in-round counter at game end), not the game''s total. The game''s total is duo_game_points (migration 441).';

COMMENT ON COLUMN matches.p1_game_points IS
    'Points player 1 scored across all rounds of the game, counted by a reporting seat that watched from 0-0. NULL = not recorded: an older client, a disconnect end, a late seat, a room not at 2 points a round, or a value outside 2*own_rounds..2*own_rounds+opp_rounds.';
COMMENT ON COLUMN matches.p2_game_points IS
    'Points player 2 scored across all rounds of the game, counted by a reporting seat that watched from 0-0. NULL = not recorded: an older client, a disconnect end, a late seat, a room not at 2 points a round, or a value outside 2*own_rounds..2*own_rounds+opp_rounds.';
COMMENT ON COLUMN team_matches.t1_game_points IS
    'Points team 1 scored across all rounds of the game, counted by a reporting seat that watched from 0-0. NULL = not recorded: an older client, a disconnect end, a late seat, a room not at 2 points a round, or a value outside 2*own_rounds..2*own_rounds+opp_rounds.';
COMMENT ON COLUMN team_matches.t2_game_points IS
    'Points team 2 scored across all rounds of the game, counted by a reporting seat that watched from 0-0. NULL = not recorded: an older client, a disconnect end, a late seat, a room not at 2 points a round, or a value outside 2*own_rounds..2*own_rounds+opp_rounds.';
COMMENT ON COLUMN ovt_matches.solo_game_points IS
    'Points the solo side scored across all rounds of the game, counted by a reporting seat that watched from 0-0. NULL = not recorded: an older client, a disconnect end, a late seat, a room not at 2 points a round, or a value outside 2*own_rounds..2*own_rounds+opp_rounds.';
COMMENT ON COLUMN ovt_matches.duo_game_points IS
    'Points the duo side scored across all rounds of the game, counted by a reporting seat that watched from 0-0. NULL = not recorded: an older client, a disconnect end, a late seat, a room not at 2 points a round, or a value outside 2*own_rounds..2*own_rounds+opp_rounds.';

DO $m441check$
DECLARE
  v_cols      integer;
  v_comments  integer;
BEGIN
  SELECT count(*) INTO v_cols
    FROM information_schema.columns
   WHERE table_schema = current_schema()
     AND (table_name, column_name) IN (('matches', 'p1_game_points'), ('matches', 'p2_game_points'),
                                       ('team_matches', 't1_game_points'), ('team_matches', 't2_game_points'),
                                       ('ovt_matches', 'solo_game_points'), ('ovt_matches', 'duo_game_points'))
     AND data_type = 'smallint' AND is_nullable = 'YES' AND column_default IS NULL;
  SELECT count(*) INTO v_comments
    FROM pg_attribute a
    JOIN pg_class t ON t.oid = a.attrelid
    JOIN pg_namespace n ON n.oid = t.relnamespace
   WHERE n.nspname = current_schema() AND NOT a.attisdropped
     AND (t.relname, a.attname) IN (('matches', 'p1_points_total'), ('matches', 'p2_points_total'),
                                    ('team_matches', 't1_points_total'), ('team_matches', 't2_points_total'),
                                    ('ovt_matches', 'solo_points_total'), ('ovt_matches', 'duo_points_total'),
                                    ('matches', 'p1_game_points'), ('matches', 'p2_game_points'),
                                    ('team_matches', 't1_game_points'), ('team_matches', 't2_game_points'),
                                    ('ovt_matches', 'solo_game_points'), ('ovt_matches', 'duo_game_points'))
     AND col_description(t.oid, a.attnum) IS NOT NULL;
  IF v_cols <> 6 OR v_comments <> 12 THEN
    RAISE EXCEPTION '441: post-check: new smallint nullable columns without default % of 6, commented columns % of 12',
      v_cols, v_comments;
  END IF;
END $m441check$;

COMMIT;
