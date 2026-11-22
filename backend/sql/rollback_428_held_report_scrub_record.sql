-- rollback_428_held_report_scrub_record.sql
-- Reverses migration 428: drops the partial index and the two columns.
--
-- ORDER: the api that reads and writes them goes first (deploy the previous
-- api, or the held-report pass, the outputs and the actions fail on the
-- missing columns).
--
-- What this loses: which held rows were rewritten and which deletions were
-- walked. The rewritten bodies and notes stay as they are. A rerun is a
-- no-op (IF EXISTS).

BEGIN;
SET LOCAL lock_timeout = '5s';

DROP INDEX IF EXISTS ix_deleted_steam_ids_held_owed;
ALTER TABLE deleted_steam_ids DROP COLUMN IF EXISTS held_rewritten_at;
ALTER TABLE match_report_quarantine DROP COLUMN IF EXISTS scrub_record;

COMMIT;
