-- rollback_438_room_exit_leaves.sql
--
-- WHAT. Reverses migration 438: drops the table room_exit_leaves (its key and
-- index go with it) and the column queue_leases.away_pings.
--
-- ORDER: the api goes first. Deploy the previous api, which never names the
-- table or the column, and then apply this file. An api of 438's build is
-- never run on a schema without them: its room-exit writer, its continuation
-- check and its hold-open check name the table.
--
-- What this loses: every leave record (a continuation or a hold in a room
-- with a record is then decided as before LEAVE-FREE-1) and every ping
-- count (each lease keeps its own expiry, today's wait).
--
-- FORM: BEGIN, the four SET LOCAL lines of 438, two IF EXISTS statements,
-- COMMIT. A second run drops nothing. The DROP COLUMN takes queue_leases'
-- ACCESS EXCLUSIVE lock for a catalog-only change; lock_timeout bounds its
-- wait at 5 s, and past it the file rolls back with nothing changed.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DROP TABLE IF EXISTS room_exit_leaves;

ALTER TABLE queue_leases
    DROP COLUMN IF EXISTS away_pings;

COMMIT;
