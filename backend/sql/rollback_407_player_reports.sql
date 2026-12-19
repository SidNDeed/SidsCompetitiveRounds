-- rollback_407_player_reports.sql
--
-- Removes what 407_player_reports.sql made, and only that. 407 comments each
-- table and index it makes 'Made by migration 407.', and when its INSERT
-- wrote the settings row player_reports_accept it writes a second row of
-- runtime_settings beside it, key player_reports_accept.made_by, value
-- 'migration 407'; an object or a row it met keeps its own state. This file
-- compares each WHOLE comment, and that row's key and value, with what 407
-- writes. It drops each of the tables player_report_filings,
-- player_report_logs and player_reports that carries 407's mark, with every
-- filing, attached log and report stored in it, drops an index 407 made on a
-- table it met, and deletes the player_reports_accept row and the made_by row
-- only when the made_by row is there. A table, index or row that stood before
-- 407 stays as it stood. Re-runnable: a second run finds no mark and drops
-- nothing.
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
-- with the temporary schema last (set_config('search_path', s || ', pg_temp',
-- true)), so a bare name reaches a temporary table of the session only when
-- the schema has none. Every mark is read by the full name; the locks and the
-- drops use bare names, each only on a table or index whose whole mark was
-- read in the schema in the same attempt. What is dropped is of a table
-- locked since then. The two settings rows are read and deleted after
-- runtime_settings was found in the schema and locked.
--
-- LOCKS, each held until COMMIT, which follows the last statement at once
-- (milliseconds on an idle box). The first block takes all of them before
-- any drop, each with NOWAIT: when one is not free the attempt ends at once,
-- gives back every lock it took (a subtransaction) and starts again 0.2 s
-- later, at most 25 times (about 5 s); then the file stops with SQLSTATE
-- 55P03 (lock_not_available) and nothing changed: run the whole file again.
-- players is last, so it is never held while the file waits.
-- They are taken in 407's order, a report before its log, players last:
-- - runtime_settings: ROW EXCLUSIVE, on every run, for the DELETE (with ROW
--   SHARE, for the two row locks). The made_by row and the
--   player_reports_accept row come right after this lock, ahead of every other
--   table: each is locked FOR UPDATE NOWAIT (the lock its DELETE takes) and
--   deleted there, so a row another session has written and not yet committed
--   ends the attempt like a table that is not free, and nothing touches
--   runtime_settings once players is locked.
-- - player_reports and player_report_logs: ACCESS EXCLUSIVE, for their drop.
-- - player_report_filings: ACCESS EXCLUSIVE, for its drop.
-- - players: ACCESS EXCLUSIVE, last, to remove from players the triggers of
--   the foreign keys of player_reports (reporter_id, reported_id, closed_by)
--   and player_report_filings (reporter_id). Every read and every write of
--   players waits until COMMIT.
-- Each table lock is taken only when that table loses something in this run.
-- On a second run the three tables are absent, nothing is dropped and
-- players is not locked.
-- The limits are 403's: lock_timeout bounds the wait of any lock a later
-- statement would still need (none on the tables and rows named above);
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
  mark7   CONSTANT text := 'Made by migration 407.';
  s       text;
  n       int;
  ns      int;
  tries   int := 0;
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
  -- The temporary schema last: a bare name below reaches it only when the schema has none (SEARCH PATH).
  PERFORM set_config('search_path', s || ', pg_temp', true);
  LOOP
    BEGIN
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
      IF reports OR filings THEN
        LOCK TABLE players IN ACCESS EXCLUSIVE MODE NOWAIT;
      END IF;
      EXIT;
    EXCEPTION WHEN lock_not_available THEN
      tries := tries + 1;
      IF tries >= 25 THEN
        RAISE EXCEPTION USING ERRCODE = 'lock_not_available',
          MESSAGE = format('407 rollback, a lock this file needs was not free in %s attempts 0.2 s apart; '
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
  RAISE NOTICE '407 rollback, dropped % table(s) and % index(es) 407 made, % the settings row; kept what 407 met; locks taken at attempt %',
    (filings::int + logs::int + reports::int), cardinality(idx),
    CASE WHEN setting THEN 'deleted' ELSE 'kept' END, tries + 1;
END $r407$;

COMMIT;
