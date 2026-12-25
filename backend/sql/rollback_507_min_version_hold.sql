-- rollback_507_min_version_hold.sql
--
-- WHAT. Takes migration 507 back: the row min_mod_version_hold_until of
-- runtime_settings is deleted, and THE HOLD ENDS from this file's commit on.
-- The next pass of the api's loop judges the raise again. With ten players on
-- the newest version and nobody on an older one seen for ten minutes, it
-- raises the lowest allowed version, about a minute after this file. A raise
-- that has happened is not taken back by any file.
--
-- The row is deleted and no older value is written, because no row stood
-- there before 507: no migration and no route of the api writes this key.
--
-- DATA ONLY. One statement. A second run writes nothing, and so does a run
-- when the row holds another time than 507's (a later end, set by another
-- migration or by a person): that hold stays.
--
-- It is no step of a code rollback: a build that does not read the row is not
-- changed by it.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DELETE FROM runtime_settings
 WHERE key = 'min_mod_version_hold_until' AND value = '2027-01-06T08:00:00Z';

COMMIT;
