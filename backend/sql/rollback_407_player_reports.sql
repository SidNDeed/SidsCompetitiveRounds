-- rollback_407_player_reports.sql
--
-- Removes what 407_player_reports.sql added: the tables player_report_logs,
-- player_reports and player_report_filings with every report, attached log
-- and filing stored in them, and the runtime_settings row
-- player_reports_accept. No other object references the three tables.
-- Re-runnable: every DROP is IF EXISTS and the DELETE of an absent row
-- deletes nothing.
--
-- THE SETTINGS ROW IS DELETED WHATEVER ITS VALUE. The key has no reader
-- without this lane, so an operator's '0' is not kept across a rollback; a
-- later forward run writes '1' again.
--
-- DEPLOY ORDER: THE API FIRST. Deploy an api build without this lane (one that
-- does not mount the player_reports router and whose delete_player_data does
-- not name player_reports), then run this file. An api that still names the
-- tables answers 500 on the five player-report routes and fails every account
-- deletion once the tables are gone.
--
-- LOCKS, each held until COMMIT, which follows the last statement at once
-- (milliseconds on an idle box):
-- - player_report_logs and player_reports: ACCESS EXCLUSIVE, for their drop.
-- - player_report_filings: ACCESS EXCLUSIVE, for its drop.
-- - players: ACCESS EXCLUSIVE, taken by DROP TABLE player_reports to remove the
--   triggers of its three foreign keys (reporter_id, reported_id, closed_by)
--   from players, and by DROP TABLE player_report_filings for its one
--   (reporter_id). Every read and every write of players waits until COMMIT.
-- - runtime_settings: ROW EXCLUSIVE for the one DELETE.
-- On a second run the three tables are absent, nothing is dropped and
-- players is not locked.
-- The limits are 403's: lock_timeout bounds the wait to take a lock (a timeout
-- rolls the whole file back with nothing dropped); idle_in_transaction_session_
-- timeout ends a session left open inside the transaction; statement_timeout
-- bounds each statement; synchronous_commit = local keeps the COMMIT from
-- waiting on the standby (391 and 401 explain each).

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DROP TABLE IF EXISTS player_report_logs;
DROP TABLE IF EXISTS player_reports;
DROP TABLE IF EXISTS player_report_filings;
DELETE FROM runtime_settings WHERE key = 'player_reports_accept';

COMMIT;
