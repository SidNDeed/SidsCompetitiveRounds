-- 492_player_reports_open.sql
--
-- WHAT. Opens the player report form: the row player_reports_accept of
-- runtime_settings goes from '0', which migration 491 wrote, to '1'. The two
-- player routes then answer a caller whose session they accept instead of
-- 503 player_reports_off. The admin routes do not read the row.
--
-- DATA ONLY, in 491's form: one statement that writes and one check block
-- that writes nothing. No table, column, index or function changes.
--
-- DEPLOY ORDER: THE API FIRST. After the batch "report mends" is verified on
-- both boxes: (1) the submit asks for the grant again under the lock, (2) the
-- two player routes answer with private, no-store, (3) the admin overview
-- counts the waiting reports. This file cannot see which api runs. It ships
-- alone, with no code change, as that batch's last step. Rollback:
-- rollback_492_player_reports_open.sql.
--
-- WHAT IT DOES ON EACH STATE, in one transaction:
--   * The row holds '0': it holds '1' afterwards, and updated_at is the time
--     of this transaction.
--   * The row holds '1' (this file ran before, or 491 never did): nothing is
--     written, updated_at included.
--   * No row (407 has not run, or was rolled back): nothing is written and a
--     NOTICE says so. Without a row the routes answer as with '0'.
--   * Any other value: nothing is written, and a NOTICE says so. The routes
--     read every value but '1' as closed.
--   * The row still holds '0' when the check block reads it: the block
--     raises, the transaction fails and nothing is written.
--
-- WHAT IT LEAVES. 407's own record beside the row, the key
-- player_reports_accept.made_by, is not touched.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

UPDATE runtime_settings SET value = '1', updated_at = now()
 WHERE key = 'player_reports_accept' AND value = '0';

DO $$
DECLARE
    v_value text;
BEGIN
    SELECT value INTO v_value
      FROM runtime_settings
     WHERE key = 'player_reports_accept';
    IF NOT FOUND THEN
        RAISE NOTICE '492: this database holds no row player_reports_accept; nothing was written';
    ELSIF v_value = '0' THEN
        RAISE EXCEPTION '492: the row player_reports_accept still holds 0';
    ELSIF v_value <> '1' THEN
        RAISE NOTICE '492: the row player_reports_accept holds neither 0 nor 1; nothing was written';
    END IF;
END
$$;

COMMIT;
