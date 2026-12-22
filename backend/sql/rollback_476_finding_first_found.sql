-- rollback_476_finding_first_found.sql
--
-- Removes seat_evidence_findings.first_found_at. NOT a release-train
-- migration.
--
-- ORDER: the api first (roll back the code that reads the column), then this
-- file. An api that still reads it answers its finding lists with an error.
--
-- The first times are lost: running 476 again fills the column from the two
-- times the rows hold then, which are later.
--
-- FORM: BEGIN, the four SET LOCAL lines, one statement, COMMIT. The bounds are
-- 476's. A second run changes nothing.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

ALTER TABLE seat_evidence_findings DROP COLUMN IF EXISTS first_found_at;

COMMIT;
