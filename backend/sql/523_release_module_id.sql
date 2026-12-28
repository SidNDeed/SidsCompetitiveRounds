-- 523_release_module_id.sql
--
-- WHAT. Two nullable columns on mod_release_digests:
--
--   module_id    the module id the compiler wrote into the released file (its
--                Mvid), lower case with dashes, 36 characters
--   file_length  the length of that file in bytes
--
-- A registered release was known by the digest of its file alone. A digest says
-- that a file is another one and nothing of how: a release that was changed
-- after the build and a build of the source made elsewhere read alike. The
-- module id stays when the bytes of a built file are changed, and is another
-- one in a build that differs, so the two are now told apart as far as the
-- record of a player states them.
--
-- Both are null, or both are set: a CHECK holds that, and the form of the id
-- and the bounds of the length are the api's own. No default and no fill: a
-- release registered before this file has neither until
-- tools/register_release_digests.py is run for it again.
--
-- Requires 368 (the table). Reads and writes no row.
--
-- DEPLOY ORDER: THIS FILE FIRST, then the api. The older api never names the
-- columns: its inserts leave them null. The newer api names them only when a
-- registration gives them; what it reads of them reads as absent on a table
-- without them.
--
-- RE-RUNS. Each step stands under its own guard on the catalog: a second run
-- issues no ALTER and moves no stored value.
--
-- LOCKS. ADD COLUMN and ADD CONSTRAINT take ACCESS EXCLUSIVE on
-- mod_release_digests, held to COMMIT; neither column has a default, so no row
-- is rewritten, and the CHECK reads the few rows there are. lock_timeout bounds
-- the wait (5 s), statement_timeout the one DO block and
-- idle_in_transaction_session_timeout a runner stopped before COMMIT (25 s +
-- 5 s). synchronous_commit = local: the COMMIT waits for no standby. The table
-- holds one row per released file.
--
-- FORM: BEGIN, the four SET LOCAL lines, one DO block, COMMIT.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $module_id$
DECLARE
  tab regclass := to_regclass(format('%I.mod_release_digests', current_schema()));
  got text;
BEGIN
  IF tab IS NULL THEN
    RAISE EXCEPTION 'release_module_id: mod_release_digests is missing in schema %', current_schema();
  END IF;

  IF NOT EXISTS (SELECT 1 FROM pg_attribute a
                  WHERE a.attrelid = tab AND a.attname = 'module_id' AND NOT a.attisdropped) THEN
    ALTER TABLE mod_release_digests ADD COLUMN module_id VARCHAR(36);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_attribute a
                  WHERE a.attrelid = tab AND a.attname = 'file_length' AND NOT a.attisdropped) THEN
    ALTER TABLE mod_release_digests ADD COLUMN file_length INTEGER;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint c
                  WHERE c.conrelid = tab AND c.conname = 'mod_release_digests_module_id_ck') THEN
    ALTER TABLE mod_release_digests ADD CONSTRAINT mod_release_digests_module_id_ck
      CHECK ((module_id IS NULL) = (file_length IS NULL));
  END IF;

  -- The post-check: the guards above only ask whether a name exists.
  SELECT string_agg(a.attname || ' ' || format_type(a.atttypid, a.atttypmod)
                    || CASE WHEN a.attnotnull THEN ' not null' ELSE '' END
                    || CASE WHEN a.atthasdef THEN ' default' ELSE '' END, ', ' ORDER BY a.attname)
    INTO got
    FROM pg_attribute a
   WHERE a.attrelid = tab AND a.attname IN ('file_length', 'module_id') AND NOT a.attisdropped;
  IF got IS DISTINCT FROM 'file_length integer, module_id character varying(36)' THEN
    RAISE EXCEPTION 'release_module_id: the columns are "%", not the two nullable ones of this file',
      coalesce(got, 'missing');
  END IF;
END
$module_id$;

COMMIT;
