-- rollback_478_flag_unfound.sql
--
-- Removes seat_evidence_findings.unfound_rev and unfound_at, and the index
-- ix_seat_evidence_findings_flag. NOT a release-train migration.
--
-- ORDER: either way round. The api of 478 looks for the columns before it
-- writes them and reads them as absent when they are gone, so it runs on the
-- table without them: it marks nothing and says nothing about any flag.
-- A judging that found the columns and is still running when they go ends in
-- an error, is rolled back and runs again.
--
-- The marks are lost. After 478 runs again, a flag has no answer until its
-- game or sitting is judged again. No finding, flag or review is touched.
--
-- FORM: BEGIN, the four SET LOCAL lines, two statements, COMMIT. The bounds
-- are 478's. A second run changes nothing.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DROP INDEX IF EXISTS ix_seat_evidence_findings_flag;
ALTER TABLE seat_evidence_findings DROP COLUMN IF EXISTS unfound_rev, DROP COLUMN IF EXISTS unfound_at;

COMMIT;
