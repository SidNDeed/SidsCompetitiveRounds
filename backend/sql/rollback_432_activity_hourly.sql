-- Rollback of 432 (ADMIN-OVERVIEW-1): drops activity_hourly and its rows. Run
-- it only AFTER the code of that lane is rolled back: its loop writes the table
-- every minute and GET /api/v1/admin/overview reads it. The hours it held are
-- not kept anywhere else. Safe to run twice: the drop is guarded.
--
-- BOUNDS, set right after BEGIN as in 432 (learning #1072): 5 s on each lock
-- wait, 25 s on each top-level statement, 5 s on a pause between statements,
-- and synchronous_commit = local. The statement and idle budgets are separate
-- (PostgreSQL 16 has no transaction_timeout), so the longest this file can
-- hold its lock before its COMMIT is their SUM, 30 s, and that holds because
-- the work is ONE statement, the one DROP.
-- THE COMMIT. PostgreSQL disables the statement timer before it commits, so
-- the COMMIT's own work is outside every timeout above, and the lock is held
-- until it ends. synchronous_commit = local keeps that work LOCAL: it never
-- waits for a standby's confirmation, whatever synchronous_standby_names says
-- now or later.
-- BOUNDED: everything before COMMIT, the lock wait (5 s, inside the DROP's
-- 25 s) and the hold up to COMMIT (statement 25 s + idle 5 s = 30 s).
-- NOT BOUNDED: the COMMIT's local completion (the WAL flush and the
-- transaction-status write), which no PostgreSQL setting bounds. The hold is
-- therefore 30 s plus the COMMIT's local completion.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DROP TABLE IF EXISTS activity_hourly;

COMMIT;
