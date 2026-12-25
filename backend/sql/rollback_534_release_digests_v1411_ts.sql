-- rollback_534_release_digests_v1411_ts.sql
--
-- WHAT. Takes migration 534 back: the one row it enters in mod_release_digests
-- (v1.41.1 thunderstore commit 417d14e02de2) is deleted, named by its version,
-- variant, commit and DLL digest. No other row of the table is touched. The
-- DO block raises when that row is still there after the DELETE; the
-- transaction then fails and nothing changes.
--
-- DATA ONLY. A second run deletes nothing.

BEGIN;

DELETE FROM mod_release_digests
 WHERE version = '1.41.1'
   AND variant = 'thunderstore'
   AND commit_sha = '417d14e02de2'
   AND dll_sha256 = '84c08aec311ab88bfb5f0773118afb4df2beda89c8be456d17f05b86ffe0b49e';

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM mod_release_digests
              WHERE version = '1.41.1'
                AND variant = 'thunderstore'
                AND commit_sha = '417d14e02de2'
                AND dll_sha256 = '84c08aec311ab88bfb5f0773118afb4df2beda89c8be456d17f05b86ffe0b49e') THEN
    RAISE EXCEPTION 'rollback 534: the v1.41.1 thunderstore row is still in mod_release_digests after its DELETE; nothing was committed';
  END IF;
END $$;

COMMIT;
