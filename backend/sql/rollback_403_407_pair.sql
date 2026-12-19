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
-- 'Made by migration 407.', and when its INSERT wrote the settings row
-- player_reports_accept it writes a second row of runtime_settings beside it
-- (key player_reports_accept.made_by, value 'migration 407'); 403 comments
-- each column and the index it makes 'Made by migration 403.' and
-- ovt_match_telemetry with the longer text of mark_table below. This file
-- compares each WHOLE comment, and that row's key and value, with what the
-- two files write, never a part of it. It drops each marked table, index and
-- column, deletes the player_reports_accept row and the made_by row only when
-- the made_by row is there, and keeps everything the two files met as it
-- stood. DATA: what the marked tables and columns hold is discarded with no
-- copy (every report, attached log and filing; every 403 column and the 1v2
-- telemetry table), as each single rollback file states.
--
-- SEARCH PATH. The tables both files name are resolved once on the
-- session's search_path (permanent tables of one schema, or the file
-- stops), and search_path is set, for this transaction only, to that schema
-- with the temporary schema last (set_config('search_path', s || ', pg_temp',
-- true)), so a bare name reaches a temporary table of the session only when
-- the schema has none. Every mark is read by the full name; the locks and the
-- drops use bare names, each only on a table, column or index whose whole
-- mark was read in the schema in the same attempt. What is dropped is of a
-- table locked since then. The two settings rows are read and deleted after
-- runtime_settings was found in the schema and locked.
--
-- LOCKS, each held until COMMIT, which follows at once. The first block
-- takes all of them before any drop, in the api's read order with players
-- last, each with NOWAIT: when one is not free the attempt ends at once,
-- gives back every lock it took (a subtransaction) and starts again 0.2 s
-- later, at most 25 times (about 5 s); then the file stops with SQLSTATE
-- 55P03 (lock_not_available) and nothing changed: run the whole file again.
-- players is last, so it is never held while the file waits.
-- - runtime_settings: ROW EXCLUSIVE, on every run, for the DELETE (with ROW
--   SHARE, for the two row locks). The made_by row and the
--   player_reports_accept row come right after this lock, ahead of every other
--   table: each is locked FOR UPDATE NOWAIT (the lock its DELETE takes) and
--   deleted there, so a row another session has written and not yet committed
--   ends the attempt like a table that is not free, and nothing touches
--   runtime_settings once players is locked.
-- - team_matches, team_match_telemetry and ovt_matches: ACCESS EXCLUSIVE, for
--   the drop of their marked columns (ovt_matches also for
--   ovt_match_telemetry's foreign key).
-- - ovt_match_telemetry: ACCESS EXCLUSIVE, for its drop (or its index's).
-- - ffa_match_players: ACCESS EXCLUSIVE, for its marked columns.
-- - player_reports, player_report_logs and player_report_filings, in that
--   order: ACCESS EXCLUSIVE, for their drop.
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
  mark7    CONSTANT text := 'Made by migration 407.';
  mark     CONSTANT text := 'Made by migration 403.';
  -- 403's own text, whole; rollback_403 holds the same.
  mark_table CONSTANT text :=
    'Per-seat 1v2 telemetry (migration 403), the team_match_telemetry shape plus '
    'damage_dealt, kills, deaths, kill_timeline and death_times. Rows exist only '
    'for seats whose blob reached the reporter; NULL = not recorded (#257). '
    'Made by migration 403.';
  s        text;
  n        int;
  ns       int;
  tries    int := 0;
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
  -- The temporary schema last: a bare name below reaches it only when the schema has none (SEARCH PATH).
  PERFORM set_config('search_path', s || ', pg_temp', true);
  LOOP
    BEGIN
      -- 407's marks
      reports := coalesce(obj_description(to_regclass(s || '.player_reports'), 'pg_class') = mark7, false);
      logs := coalesce(obj_description(to_regclass(s || '.player_report_logs'), 'pg_class') = mark7, false);
      filings := coalesce(obj_description(to_regclass(s || '.player_report_filings'), 'pg_class') = mark7, false);
      SELECT coalesce(array_agg(u.i), '{}') INTO idx
        FROM unnest(ARRAY['ix_player_reports_status_time', 'ix_player_reports_reported_time',
                          'ix_player_report_filings_reporter_time'],
                    ARRAY['player_reports', 'player_reports', 'player_report_filings']) AS u(i, t)
       WHERE obj_description(to_regclass(s || '.' || u.i), 'pg_class') = mark7
         AND NOT (u.t = 'player_reports' AND reports)
         AND NOT (u.t = 'player_report_filings' AND filings);
      -- 403's marks
      drop_table := coalesce(obj_description(to_regclass(s || '.ovt_match_telemetry'), 'pg_class') = mark_table, false);
      drop_index := NOT drop_table
                    AND coalesce(obj_description(to_regclass(s || '.idx_omt_match'), 'pg_class') = mark, false);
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
        JOIN pg_attribute a ON a.attrelid = to_regclass(s || '.' || u.t) AND a.attname = u.c
                           AND a.attnum > 0 AND NOT a.attisdropped
       WHERE col_description(a.attrelid, a.attnum) = mark;
      -- every lock, in the api's read order, players last
      LOCK TABLE runtime_settings IN ROW EXCLUSIVE MODE NOWAIT;
      -- 407's record of the switch row, and the row, before any other table.
      PERFORM 1 FROM runtime_settings
        WHERE key = 'player_reports_accept.made_by' AND value = 'migration 407' FOR UPDATE NOWAIT;
      setting := FOUND;
      IF setting THEN
        PERFORM 1 FROM runtime_settings WHERE key = 'player_reports_accept' FOR UPDATE NOWAIT;
DELETE FROM runtime_settings WHERE key = 'player_reports_accept';
DELETE FROM runtime_settings WHERE key = 'player_reports_accept.made_by';
      END IF;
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
          MESSAGE = format('403 and 407 rollback: a lock this file needs was not free in %s attempts 0.2 s apart; '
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
