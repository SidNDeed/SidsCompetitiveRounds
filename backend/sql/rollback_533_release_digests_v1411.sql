-- rollback_533_release_digests_v1411.sql
--
-- WHAT. Takes migration 533 back: the one row it enters in mod_release_digests
-- (v1.41.1 standalone commit 417d14e02de2) is deleted, named by its version,
-- variant, commit and DLL digest. No other row of the table is touched. The
-- DO block raises when that row is still there after the DELETE; the
-- transaction then fails and nothing changes.
--
-- DATA ONLY. A second run deletes nothing.

BEGIN;

DELETE FROM mod_release_digests
 WHERE version = '1.41.1'
   AND variant = 'standalone'
   AND commit_sha = '417d14e02de2'
   AND dll_sha256 = 'cf716e30ea63784a53f6dc1adc5c19c64c001eb8fdf1dabf1abb742924ac0c20';

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM mod_release_digests
              WHERE version = '1.41.1'
                AND variant = 'standalone'
                AND commit_sha = '417d14e02de2'
                AND dll_sha256 = 'cf716e30ea63784a53f6dc1adc5c19c64c001eb8fdf1dabf1abb742924ac0c20') THEN
    RAISE EXCEPTION 'rollback 533: the v1.41.1 standalone row is still in mod_release_digests after its DELETE; nothing was committed';
  END IF;
END $$;

COMMIT;
