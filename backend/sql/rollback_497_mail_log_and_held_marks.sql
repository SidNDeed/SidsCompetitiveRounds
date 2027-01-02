-- rollback_497_mail_log_and_held_marks.sql
-- Reverses migration 497: drops its three indexes and its four columns.
--
-- ORDER: the api that reads and writes them goes first (deploy the previous
-- api, or its log sweep is slower and its mail marks, censor keys and
-- held-report walk fail on the missing columns). Without the index of
-- player_items the shop answers the same and reads the table whole.
--
-- What this loses: which mails still owe a Discord copy, which censored sends
-- were repeats, and how far an unfinished walk of the held reports had come
-- (the next one begins at the first row). No mail, no report and no finished
-- walk is touched.
--
-- FORM: the index of player_items goes first, CONCURRENTLY and so outside of a
-- transaction: run the file statement by statement (psql -f or stdin). Then five
-- transactions, one table to each, with the same four lines as the migration.
-- The first step waits for the transactions that have player_items open, for 3
-- minutes at most: a statement_timeout stands in front of it and is taken away
-- behind it. Stopped there, the index stays and is not valid.
-- Stopped half way (that, or a lock not given in 5 s): run it again whole, every
-- step is IF EXISTS and a second run changes nothing.

SET statement_timeout = '3min';
DROP INDEX CONCURRENTLY IF EXISTS idx_player_items_item;
RESET statement_timeout;

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DROP INDEX IF EXISTS ix_bug_reports_log_filename;

COMMIT;

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

ALTER TABLE match_report_quarantine DROP COLUMN IF EXISTS scrub_seen;

COMMIT;

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

ALTER TABLE deleted_steam_ids DROP COLUMN IF EXISTS held_walked_to;

COMMIT;

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

ALTER TABLE mail_censor_hits DROP COLUMN IF EXISTS idempotency_key;

COMMIT;

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DROP INDEX IF EXISTS ix_mail_messages_relay_owed;
ALTER TABLE mail_messages DROP COLUMN IF EXISTS relay_owed_at;

COMMIT;
