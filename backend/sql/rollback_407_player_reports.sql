-- rollback_407_player_reports.sql
--
-- Removes what 407_player_reports.sql made, and only that. 407 comments each
-- table and index it makes 'Made by migration 407.', and names the settings
-- row in player_reports' mark when its INSERT wrote that row; an object or a
-- row it met keeps its own state. This file drops each of the tables
-- player_report_filings, player_report_logs and player_reports that carries
-- 407's mark, with every filing, attached log and report stored in it, drops
-- an index 407 made on a table it met, and deletes the runtime_settings row
-- player_reports_accept when the mark says 407 wrote it; on a player_reports
-- 407 met, it then clears the mark 407 left there. A table, index or row that
-- stood before 407 stays as it stood. No other object references the three
-- tables. Re-runnable: a second run finds no mark and drops nothing.
--
-- THE SETTINGS ROW 407 WROTE IS DELETED WHATEVER ITS VALUE. The key has no
-- reader without this lane, so an operator's '0' is not kept across a
-- rollback; a later forward run writes '1' again. A row that stood before 407
-- ran stays, with its value.
--
-- DEPLOY ORDER: THE API FIRST. Deploy an api build without this lane (one that
-- does not mount the player_reports router and whose delete_player_data does
-- not name player_reports), then run this file. An api that still names the
-- tables answers 500 on the five player-report routes and fails every account
-- deletion once the tables are gone.
--
-- SEARCH PATH. As in 407: players and runtime_settings are resolved once on
-- the session's search_path (permanent tables of one schema, or the file
-- stops), and search_path is set, for this transaction only, to that schema
-- followed by pg_temp, so the marks are read and the drops made there.
--
-- LOCKS, each held until COMMIT, which follows the last statement at once
-- (milliseconds on an idle box). The first block takes all of them before
-- any drop, each with NOWAIT: when one is not free the attempt ends at once,
-- gives back every lock it took (a subtransaction) and starts again 0.2 s
-- later, at most 25 times (about 5 s); then the file stops with SQLSTATE
-- 55P03 (lock_not_available) and nothing changed: run the whole file again.
-- runtime_settings is locked NOWAIT ahead of players, but that lock does not cover a row of it another session holds: the DELETE of that row can wait up to lock_timeout (5 s) while players is held.
-- They are taken in 407's order, a report before its log, players last:
-- - runtime_settings: ROW EXCLUSIVE, on every run, for the DELETE.
-- - player_reports and player_report_logs: ACCESS EXCLUSIVE, for their drop.
--   (player_reports SHARE UPDATE EXCLUSIVE instead when the file only clears
--   407's mark on a player_reports 407 met.)
-- - player_report_filings: ACCESS EXCLUSIVE, for its drop.
-- - players: ACCESS EXCLUSIVE, last, to remove from players the triggers of
--   the foreign keys of player_reports (reporter_id, reported_id, closed_by)
--   and player_report_filings (reporter_id). Every read and every write of
--   players waits until COMMIT.
-- Each table lock is taken only when that table loses something in this run.
-- On a second run the three tables are absent, nothing is dropped and
-- players is not locked.
-- The limits are 403's: lock_timeout bounds the wait of any lock a later
-- statement would still need (none, by the list above);
-- idle_in_transaction_session_timeout ends a session left open inside the
-- transaction; statement_timeout bounds each statement; synchronous_commit =
-- local keeps the COMMIT from waiting on the standby (391 and 401 explain
-- each).

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $r407$
DECLARE
  needed  CONSTANT text[] := ARRAY['runtime_settings', 'players'];
  made    CONSTANT text := 'Made by migration 407.';
  with_row CONSTANT text := 'Made by migration 407, with the player_reports_accept row.';
  met_row CONSTANT text := 'Met by migration 407, which made the player_reports_accept row.';
  s       text;
  n       int;
  ns      int;
  tries   int := 0;
  mark    text;
  reports boolean;
  logs    boolean;
  filings boolean;
  setting boolean;
  idx     text[];
  item    text;
BEGIN
  SELECT count(c.oid), count(DISTINCT c.relnamespace), min(c.relnamespace::regnamespace::text)
    INTO n, ns, s
    FROM unnest(needed) AS t(name)
    LEFT JOIN pg_class c ON c.oid = to_regclass(t.name)
                        AND c.relkind IN ('r', 'p') AND c.relpersistence = 'p';
  IF n <> cardinality(needed) OR ns <> 1 THEN
    RAISE EXCEPTION '407 rollback % must be permanent tables of one schema on search_path % (found % of %, in % schema(s))',
      needed, current_setting('search_path'), n, cardinality(needed), ns;
  END IF;
  PERFORM set_config('search_path', s || ', pg_temp', true);
  LOOP
    BEGIN
      mark := obj_description(to_regclass('player_reports'), 'pg_class');
      reports := coalesce(mark IN (made, with_row), false);
      setting := coalesce(mark IN (with_row, met_row), false);
      logs := coalesce(obj_description(to_regclass('player_report_logs'), 'pg_class') = made, false);
      filings := coalesce(obj_description(to_regclass('player_report_filings'), 'pg_class') = made, false);
      SELECT coalesce(array_agg(u.i), '{}') INTO idx
        FROM unnest(ARRAY['ix_player_reports_status_time', 'ix_player_reports_reported_time',
                          'ix_player_report_filings_reporter_time'],
                    ARRAY['player_reports', 'player_reports', 'player_report_filings']) AS u(i, t)
       WHERE obj_description(to_regclass(u.i), 'pg_class') = made
         AND NOT (u.t = 'player_reports' AND reports)
         AND NOT (u.t = 'player_report_filings' AND filings);
      LOCK TABLE runtime_settings IN ROW EXCLUSIVE MODE NOWAIT;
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
      IF reports OR filings THEN
        LOCK TABLE players IN ACCESS EXCLUSIVE MODE NOWAIT;
      END IF;
      EXIT;
    EXCEPTION WHEN lock_not_available THEN
      tries := tries + 1;
      IF tries >= 25 THEN
        RAISE EXCEPTION USING ERRCODE = 'lock_not_available',
          MESSAGE = format('407 rollback, a table this file locks was not free in %s attempts 0.2 s apart; '
                           'nothing changed, run the whole file again', tries);
      END IF;
      PERFORM pg_sleep(0.2);
    END;
  END LOOP;
  FOREACH item IN ARRAY idx LOOP
    EXECUTE format('DROP INDEX IF EXISTS %I', item);
  END LOOP;
  IF filings THEN
DROP TABLE IF EXISTS player_report_filings;
  END IF;
  IF logs THEN
DROP TABLE IF EXISTS player_report_logs;
  END IF;
  IF reports THEN
DROP TABLE IF EXISTS player_reports;
  END IF;
  IF setting THEN
DELETE FROM runtime_settings WHERE key = 'player_reports_accept';
  END IF;
  IF mark = met_row THEN
    COMMENT ON TABLE player_reports IS NULL;
  END IF;
  RAISE NOTICE '407 rollback, dropped % table(s) and % index(es) 407 made, % the settings row; kept what 407 met; locks taken at attempt %',
    (filings::int + logs::int + reports::int), cardinality(idx),
    CASE WHEN setting THEN 'deleted' ELSE 'kept' END, tries + 1;
END $r407$;

COMMIT;
