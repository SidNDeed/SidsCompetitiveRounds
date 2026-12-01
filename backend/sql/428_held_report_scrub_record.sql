-- 428: a held report's scrub record, and the deletion ledger's "held reports
-- rewritten at" (item 43, the held reports of a deleted account).
--
-- Two nullable columns and one partial index, every step guarded:
--   match_report_quarantine.scrub_record  jsonb, NULL until the held-report
--       pass rewrites the row. Written by that pass alone, in the same UPDATE
--       as the rewritten body and note: {"v": 1, "slots": [the participant
--       entry numbers rewritten], "refs": [the reference fields rewritten
--       that match no entry], "owned": {each reference field rewritten with
--       an entry: that entry's number}, "room_hidden": whether the row's room
--       text is hidden}. It holds no time. It identifies nobody. A row has a deleted
--       participant when this is not NULL or when a ledger read finds one of
--       its participant ids; the shape of a stored id proves nothing.
--   deleted_steam_ids.held_rewritten_at   timestamptz, NULL at the deletion;
--       set by the pass once a whole walk of the held rows rewrote what named
--       the deletion with no row skipped and no error. Every ledger row is
--       NULL after this file, so the first passes after the deploy walk the
--       held rows once.
--   ix_deleted_steam_ids_held_owed        the pass's probe: is any deletion
--       still owed a walk.
--
-- DEPLOY ORDER: THIS FILE FIRST, then the api (which reads and writes both
-- columns). Safe to apply twice. Rollback: rollback_428_held_report_scrub_record.sql,
-- after the api is rolled back.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '25s';

ALTER TABLE match_report_quarantine
    ADD COLUMN IF NOT EXISTS scrub_record jsonb DEFAULT NULL;

ALTER TABLE deleted_steam_ids
    ADD COLUMN IF NOT EXISTS held_rewritten_at timestamptz DEFAULT NULL;

CREATE INDEX IF NOT EXISTS ix_deleted_steam_ids_held_owed
    ON deleted_steam_ids (deleted_at)
    WHERE held_rewritten_at IS NULL;

DO $m428$
DECLARE n_ integer;
BEGIN
  SELECT count(*) INTO n_ FROM information_schema.columns
   WHERE table_schema = current_schema()
     AND ((table_name = 'match_report_quarantine' AND column_name = 'scrub_record' AND data_type = 'jsonb')
       OR (table_name = 'deleted_steam_ids' AND column_name = 'held_rewritten_at'
           AND data_type = 'timestamp with time zone'));
  IF n_ <> 2 THEN
    RAISE EXCEPTION '428: post-check FAILED: % of 2 columns present with their types', n_;
  END IF;
  RAISE NOTICE '428: post-check OK: scrub_record and held_rewritten_at ready';
END
$m428$;

COMMIT;
