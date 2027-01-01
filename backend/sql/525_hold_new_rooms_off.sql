-- 525_hold_new_rooms_off.sql
--
-- WHAT. Switches new kept places off: makes the row hold_new_rooms of
-- runtime_settings with the value 'off'. From this file's commit on, the api
-- opens no hold for a seat that leaves a 2v2 or a 1v2; it answers refused,
-- switched_off, in rooms that run as in new ones. A place that is kept at that
-- moment is kept to its end. No restart is needed.
--
-- DATA ONLY: one block that reads the row and then makes it. No table, column,
-- index or function changes.
--
-- DEPLOY ORDER: THE API FIRST. The build that reads the row (small batch 2,
-- small_server_build 3) is on both boxes before it. An older build does not
-- read the row. This file cannot see which api runs. Rollback:
-- rollback_525_hold_new_rooms_off.sql.
--
-- WHAT IT DOES ON EACH STATE, in one transaction. It says which one it met:
--   * No row, as every database has it that this file never ran on: the row is
--     made. NOTICE "525: done".
--   * The row holds 'off' (this file ran before, or a person was faster): the
--     block raises "525: refused: ... off already, since <time>". Nothing is
--     written. THE SWITCH STANDS THEN; this answer is no fault.
--   * The row holds any other value: the block raises and names the value and
--     its time. Nothing is written: somebody set it, and that is read first.
--   * More than one row: the block raises. The key is the primary key of the
--     table (242), so only a table of another form can hold two.
--
-- WHAT IT LEAVES. Every other row of runtime_settings; holds that are open;
-- the rooms' flags, the game ids and the reports, which do not read the row.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $$
DECLARE
    v_rows  bigint;
    v_value text;
    v_at    timestamptz;
BEGIN
    SELECT count(*), min(value), min(updated_at) INTO v_rows, v_value, v_at
      FROM runtime_settings
     WHERE key = 'hold_new_rooms';
    IF v_rows > 1 THEN
        RAISE EXCEPTION '525: refused: this database holds % rows hold_new_rooms; nothing was written', v_rows;
    ELSIF v_rows = 1 AND v_value = 'off' THEN
        RAISE EXCEPTION '525: refused: hold_new_rooms is off already, since %; nothing was written', v_at;
    ELSIF v_rows = 1 THEN
        RAISE EXCEPTION '525: refused: hold_new_rooms holds %, since %; nothing was written', quote_literal(v_value), v_at;
    END IF;
    INSERT INTO runtime_settings (key, value) VALUES ('hold_new_rooms', 'off')
    RETURNING updated_at INTO v_at;
    RAISE NOTICE '525: done: hold_new_rooms is off, since %; a place that is kept now is kept to its end', v_at;
END
$$;

COMMIT;
