-- rollback_403_407_pair.sql
-- The one rollback file of the entry that applies 403_report_mode_parity.sql
-- and 407_player_reports.sql together: it undoes 407's objects first, then
-- 403's, in one transaction, and removes only what those two files made.
-- What it reads and does is exactly what rollback_407_player_reports.sql and
-- then rollback_403_report_mode_parity.sql read and do; those two files stay
-- for a rollback of one migration alone. 406 is not part of this entry.
--
-- DEPLOY ORDER: THE API FIRST (an api without the two lanes), then this file.
--
-- ONLY WHAT THE TWO FILES MADE. 407 comments each table and index it makes
-- 'Made by migration 407.' and names the settings row in player_reports' mark
-- when its INSERT wrote that row; 403 comments each object it makes 'Made by
-- migration 403.' (ovt_match_telemetry's comment ends with that sentence).
-- This file drops each marked table, index and column, deletes the
-- player_reports_accept row only when 407's mark says 407 wrote it (then
-- clearing the mark on a player_reports 407 met), and keeps everything the
-- two files met as it stood. DATA: what the marked tables and
-- columns hold is discarded with no copy (every report, attached log and
-- filing; every 403 column and the 1v2 telemetry table), as each single
-- rollback file states.
--
-- SEARCH PATH. The tables both files name are resolved once on the
-- session's search_path (permanent tables of one schema, or the file
-- stops), and search_path is set, for this transaction only, to that schema
-- followed by pg_temp, so every mark is read and every drop made there.
--
-- LOCKS, each held until COMMIT, which follows at once. The first block
-- takes all of them before any drop, in the api's read order with players
-- last, each with NOWAIT: when one is not free the attempt ends at once,
-- gives back every lock it took (a subtransaction) and starts again 0.2 s
-- later, at most 25 times (about 5 s); then the file stops with SQLSTATE
-- 55P03 (lock_not_available) and nothing changed: run the whole file again.
-- So no request queues behind it and it never holds players while it waits.
-- - runtime_settings: ROW EXCLUSIVE, on every run, for the DELETE.
-- - team_matches, team_match_telemetry and ovt_matches: ACCESS EXCLUSIVE, for
--   the drop of their marked columns (ovt_matches also for
--   ovt_match_telemetry's foreign key).
-- - ovt_match_telemetry: ACCESS EXCLUSIVE, for its drop (or its index's).
-- - ffa_match_players: ACCESS EXCLUSIVE, for its marked columns.
-- - player_reports, player_report_logs and player_report_filings, in that
--   order: ACCESS EXCLUSIVE, for their drop (player_reports SHARE UPDATE
--   EXCLUSIVE instead when the file only clears 407's mark on a
--   player_reports 407 met).
-- - players: ACCESS EXCLUSIVE, last, to remove the triggers of the foreign
--   keys of player_reports, player_report_filings and ovt_match_telemetry.
--   Every read and every write of players waits until COMMIT.
-- Each table lock is taken only when that table loses something in this run;
-- a second run finds no mark, drops nothing and does not lock players. The
-- other bounds are 403's: statement_timeout per statement,
-- idle_in_transaction_session_timeout for a stopped runner,
-- synchronous_commit = local for the COMMIT (391 explains each).

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $r403407$
DECLARE
  needed   CONSTANT text[] := ARRAY['runtime_settings', 'team_matches', 'team_match_telemetry',
                                    'ovt_matches', 'ffa_match_players', 'players'];
  made7    CONSTANT text := 'Made by migration 407.';
  with_row CONSTANT text := 'Made by migration 407, with the player_reports_accept row.';
  met_row  CONSTANT text := 'Met by migration 407, which made the player_reports_accept row.';
  made3    CONSTANT text := 'Made by migration 403.';
  s        text;
  n        int;
  ns       int;
  tries    int := 0;
  mark     text;
  reports  boolean;
  logs     boolean;
  filings  boolean;
  setting  boolean;
  idx      text[];
  drop_table boolean;
  drop_index boolean;
  cols     text[];
  tabs     text[];
  item     text;
BEGIN
  SELECT count(c.oid), count(DISTINCT c.relnamespace), min(c.relnamespace::regnamespace::text)
    INTO n, ns, s
    FROM unnest(needed) AS t(name)
    LEFT JOIN pg_class c ON c.oid = to_regclass(t.name)
                        AND c.relkind IN ('r', 'p') AND c.relpersistence = 'p';
  IF n <> cardinality(needed) OR ns <> 1 THEN
    RAISE EXCEPTION '403 and 407 rollback: % must be permanent tables of one schema on search_path % (found % of %, in % schema(s))',
      needed, current_setting('search_path'), n, cardinality(needed), ns;
  END IF;
  PERFORM set_config('search_path', s || ', pg_temp', true);
  LOOP
    BEGIN
      -- 407's marks
      mark := obj_description(to_regclass('player_reports'), 'pg_class');
      reports := coalesce(mark IN (made7, with_row), false);
      setting := coalesce(mark IN (with_row, met_row), false);
      logs := coalesce(obj_description(to_regclass('player_report_logs'), 'pg_class') = made7, false);
      filings := coalesce(obj_description(to_regclass('player_report_filings'), 'pg_class') = made7, false);
      SELECT coalesce(array_agg(u.i), '{}') INTO idx
        FROM unnest(ARRAY['ix_player_reports_status_time', 'ix_player_reports_reported_time',
                          'ix_player_report_filings_reporter_time'],
                    ARRAY['player_reports', 'player_reports', 'player_report_filings']) AS u(i, t)
       WHERE obj_description(to_regclass(u.i), 'pg_class') = made7
         AND NOT (u.t = 'player_reports' AND reports)
         AND NOT (u.t = 'player_report_filings' AND filings);
      -- 403's marks
      drop_table := coalesce(obj_description(to_regclass('ovt_match_telemetry'), 'pg_class') LIKE '%' || made3, false);
      drop_index := NOT drop_table
                    AND coalesce(obj_description(to_regclass('idx_omt_match'), 'pg_class') = made3, false);
      SELECT coalesce(array_agg(u.t || '.' || u.c ORDER BY u.o), '{}'),
             coalesce(array_agg(DISTINCT u.t), '{}')
        INTO cols, tabs
        FROM unnest(ARRAY['team_matches', 'team_matches', 'team_match_telemetry',
                          'team_match_telemetry', 'team_match_telemetry', 'team_match_telemetry',
                          'team_match_telemetry', 'ovt_matches', 'ovt_matches',
                          'ffa_match_players', 'ffa_match_players'],
                    ARRAY['point_timeline', 'point_times', 'damage_dealt', 'kills', 'deaths',
                          'kill_timeline', 'death_times', 'point_timeline', 'point_times',
                          'deaths', 'death_times']) WITH ORDINALITY AS u(t, c, o)
        JOIN pg_attribute a ON a.attrelid = to_regclass(u.t) AND a.attname = u.c
                           AND a.attnum > 0 AND NOT a.attisdropped
       WHERE col_description(a.attrelid, a.attnum) = made3;
      -- every lock, in the api's read order, players last
      LOCK TABLE runtime_settings IN ROW EXCLUSIVE MODE NOWAIT;
      IF 'team_matches' = ANY (tabs) THEN
        LOCK TABLE team_matches IN ACCESS EXCLUSIVE MODE NOWAIT;
      END IF;
      IF 'team_match_telemetry' = ANY (tabs) THEN
        LOCK TABLE team_match_telemetry IN ACCESS EXCLUSIVE MODE NOWAIT;
      END IF;
      IF drop_table OR 'ovt_matches' = ANY (tabs) THEN
        LOCK TABLE ovt_matches IN ACCESS EXCLUSIVE MODE NOWAIT;
      END IF;
      IF drop_table OR drop_index THEN
        LOCK TABLE ovt_match_telemetry IN ACCESS EXCLUSIVE MODE NOWAIT;
      END IF;
      IF 'ffa_match_players' = ANY (tabs) THEN
        LOCK TABLE ffa_match_players IN ACCESS EXCLUSIVE MODE NOWAIT;
      END IF;
      IF reports OR logs OR 'ix_player_reports_status_time' = ANY (idx)
         OR 'ix_player_reports_reported_time' = ANY (idx) THEN
        LOCK TABLE player_reports IN ACCESS EXCLUSIVE MODE NOWAIT;
      ELSIF mark = met_row THEN
        LOCK TABLE player_reports IN SHARE UPDATE EXCLUSIVE MODE NOWAIT;
      END IF;
      IF logs THEN
        LOCK TABLE player_report_logs IN ACCESS EXCLUSIVE MODE NOWAIT;
      END IF;
      IF filings OR 'ix_player_report_filings_reporter_time' = ANY (idx) THEN
        LOCK TABLE player_report_filings IN ACCESS EXCLUSIVE MODE NOWAIT;
      END IF;
      IF reports OR filings OR drop_table THEN
        LOCK TABLE players IN ACCESS EXCLUSIVE MODE NOWAIT;
      END IF;
      EXIT;
    EXCEPTION WHEN lock_not_available THEN
      tries := tries + 1;
      IF tries >= 25 THEN
        RAISE EXCEPTION USING ERRCODE = 'lock_not_available',
          MESSAGE = format('403 and 407 rollback: a table this file locks was not free in %s attempts 0.2 s apart; '
                           'nothing changed, run the whole file again', tries);
      END IF;
      PERFORM pg_sleep(0.2);
    END;
  END LOOP;
  -- 407's objects first
  FOREACH item IN ARRAY idx LOOP
    EXECUTE format('DROP INDEX IF EXISTS %I', item);
  END LOOP;
  IF filings THEN
    DROP TABLE player_report_filings;
  END IF;
  IF logs THEN
    DROP TABLE player_report_logs;
  END IF;
  IF reports THEN
    DROP TABLE player_reports;
  END IF;
  IF setting THEN
    DELETE FROM runtime_settings WHERE key = 'player_reports_accept';
  END IF;
  IF mark = met_row THEN
    COMMENT ON TABLE player_reports IS NULL;
  END IF;
  -- then 403's
  IF drop_table THEN
    DROP TABLE ovt_match_telemetry;
  ELSIF drop_index THEN
    DROP INDEX idx_omt_match;
  END IF;
  FOREACH item IN ARRAY cols LOOP
    EXECUTE format('ALTER TABLE %I DROP COLUMN %I', split_part(item, '.', 1), split_part(item, '.', 2));
  END LOOP;
  RAISE NOTICE '403 and 407 rollback: 407 % table(s), % index(es), the settings row %; 403 %, % of the 11 column(s); kept what they met; locks taken at attempt %',
    (filings::int + logs::int + reports::int), cardinality(idx),
    CASE WHEN setting THEN 'deleted' ELSE 'kept' END,
    CASE WHEN drop_table THEN 'ovt_match_telemetry' WHEN drop_index THEN 'idx_omt_match' ELSE 'no table' END,
    cardinality(cols), tries + 1;
END $r403407$;

COMMIT;
