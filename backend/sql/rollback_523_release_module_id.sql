-- rollback_523_release_module_id.sql
--
-- Takes back 523: the two columns of mod_release_digests and the CHECK that
-- names them. NOT a release-train migration.
--
-- ORDER: either way round for what the api reads: the page reads a missing
-- column as absent and then says nothing of how an unregistered file came to
-- be. A registration that gives a module id fails on the table without the
-- columns and writes nothing.
--
-- The module ids and lengths are lost. After 523 runs again,
-- tools/register_release_digests.py fills them from the released files. No
-- registered release and no player's record is touched.
--
-- FORM: BEGIN, the four SET LOCAL lines, two statements, COMMIT. The bounds
-- are 523's. A second run changes nothing.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

ALTER TABLE mod_release_digests DROP CONSTRAINT IF EXISTS mod_release_digests_module_id_ck;
ALTER TABLE mod_release_digests DROP COLUMN IF EXISTS module_id, DROP COLUMN IF EXISTS file_length;

COMMIT;
