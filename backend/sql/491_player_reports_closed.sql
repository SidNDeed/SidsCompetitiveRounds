-- 491_player_reports_closed.sql
--
-- WHAT. Closes the player report form: the row player_reports_accept of
-- runtime_settings goes from '1', which migration 407 wrote, to '0'. The two
-- player routes then answer 503 player_reports_off to a caller whose session
-- they accept; the admin routes do not read the row. The form stays closed
-- until the batch "report mends" is live on both boxes; that batch's last
-- step, migration 492, opens it.
--
-- DATA ONLY, in 448's form: one statement that writes and one check block
-- that writes nothing. No table, column, index or function changes.
--
-- DEPLOY ORDER: THE API FIRST. After 407, whose row it changes, and after the
-- api of 407's batch is verified on both boxes. It ships alone, with no code
-- change, and runs under the build that is live. Rollback:
-- rollback_491_player_reports_closed.sql.
--
-- WHAT IT DOES ON EACH STATE, in one transaction:
--   * The row holds '1': it holds '0' afterwards, and updated_at is the time
--     of this transaction.
--   * The row holds '0' (this file ran before, or a person closed the form):
--     nothing is written, updated_at included.
--   * No row (407 has not run, or was rolled back): nothing is written and a
--     NOTICE says so. Without a row the routes answer as with '0'.
--   * Any other value: nothing is written, and a NOTICE says so. The routes
--     read every value but '1' as closed.
--   * The row still holds '1' when the check block reads it: the block
--     raises, the transaction fails and nothing is written.
--
-- WHAT IT LEAVES. 407's own record beside the row, the key
-- player_reports_accept.made_by, is not touched: so rollback_407 and the pair
-- rollback take the row away after this file as before it, and 407 run again
-- on the standing row keeps the '0'. 407 run again after one of these two
-- rollbacks writes '1' again; this file then runs again too.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

UPDATE runtime_settings SET value = '0', updated_at = now()
 WHERE key = 'player_reports_accept' AND value = '1';

DO $$
DECLARE
    v_value text;
BEGIN
    SELECT value INTO v_value
      FROM runtime_settings
     WHERE key = 'player_reports_accept';
    IF NOT FOUND THEN
        RAISE NOTICE '491: this database holds no row player_reports_accept; nothing was written';
    ELSIF v_value = '1' THEN
        RAISE EXCEPTION '491: the row player_reports_accept still holds 1';
    ELSIF v_value <> '0' THEN
        RAISE NOTICE '491: the row player_reports_accept holds neither 0 nor 1; nothing was written';
    END IF;
END
$$;

COMMIT;
