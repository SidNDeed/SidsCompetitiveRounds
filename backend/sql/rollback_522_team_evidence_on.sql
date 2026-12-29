-- rollback_522_team_evidence_on.sql
--
-- WHAT. Takes migration 522 back: the row team_evidence_accept of
-- runtime_settings goes from '1' to '0', what migration 440 wrote, and the
-- five routes of the 2v2 and FFA records refuse every request that reads the
-- row behind this file's commit (503 team_evidence_off). A request that read
-- '1' before it still stores its one record. The stored records stay.
-- /mod-version takes its 2 back once an api process has read the row again:
-- most often within 15 seconds; while its reads are slow or fail it states the
-- old answer for up to 310. The standby reads its own copy, so its time counts
-- from the replay there. A client that has read the old answer can still send
-- a record and gets the 503.
--
-- DATA ONLY. One statement. A second run writes nothing, and so does a run
-- without the row or with another value: both read as off already. The file
-- cannot tell 522's '1' from a '1' that a person wrote.
--
-- It needs no other api and runs before a rollback of 440.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

UPDATE runtime_settings SET value = '0', updated_at = now()
 WHERE key = 'team_evidence_accept' AND value = '1';

COMMIT;
