-- rollback_521_movement_evidence_on.sql
--
-- WHAT. Takes migration 521 back: the row movement_evidence_accept of
-- runtime_settings goes from '1' to '0', and the route of the 1v1 movement
-- records stores nothing from this file's commit on. The stored records stay.
-- /mod-version stops stating them, as a rule within 15 seconds in each
-- api process; a client that has read the old answer can still send a record and
-- gets 404 movement_evidence_off.
--
-- DATA ONLY. One statement. A second run writes nothing, and so does a run
-- without the row or with another value: both read as off already. No
-- migration wrote a row before 521; the row stays with '0', which the api reads as no
-- row. The file cannot tell 521's '1' from a '1' that a person wrote.
--
-- It needs no other api and runs before a rollback of 477.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

UPDATE runtime_settings SET value = '0', updated_at = now()
 WHERE key = 'movement_evidence_accept' AND value = '1';

COMMIT;
