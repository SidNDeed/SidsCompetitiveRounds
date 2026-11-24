-- Rollback of 432 (ADMIN-OVERVIEW-1): drops activity_hourly and its rows. Run
-- it only AFTER the code of that lane is rolled back: its loop writes the table
-- every minute and GET /api/v1/admin/overview reads it. The hours it held are
-- not kept anywhere else. Safe to run twice: the drop is guarded.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';

DROP TABLE IF EXISTS activity_hourly;

COMMIT;
