-- rollback_525_hold_new_rooms_off.sql
--
-- WHAT. Takes migration 525 back: the row hold_new_rooms of runtime_settings
-- is deleted while it holds 'off', and NEW PLACES ARE KEPT AGAIN from this
-- file's commit on, in rooms that run as in new ones. No row stood there
-- before 525, so no older value is written.
--
-- DATA ONLY, in 525's form. It says what it did:
--   * The row holds 'off': it is deleted. NOTICE "525 back: done".
--   * No row: nothing is written, and a NOTICE says so.
--   * The row holds any other value: the block raises and names it, and the row
--     stays: it is not 525's.
--
-- It is no step of a code rollback: a build that does not read the row is not
-- changed by it.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $$
DECLARE
    v_value text;
    v_at    timestamptz;
BEGIN
    SELECT value, updated_at INTO v_value, v_at
      FROM runtime_settings
     WHERE key = 'hold_new_rooms';
    IF NOT FOUND THEN
        RAISE NOTICE '525 back: this database holds no row hold_new_rooms; nothing was written';
    ELSIF v_value <> 'off' THEN
        RAISE EXCEPTION '525 back: refused: hold_new_rooms holds %, since %; nothing was written', quote_literal(v_value), v_at;
    ELSE
        DELETE FROM runtime_settings WHERE key = 'hold_new_rooms' AND value = 'off';
        RAISE NOTICE '525 back: done: the row hold_new_rooms, off since %, is gone; new places are kept again', v_at;
    END IF;
END
$$;

COMMIT;
