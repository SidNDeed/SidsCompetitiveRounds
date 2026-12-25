-- 521_movement_evidence_on.sql
--
-- WHAT. Turns the store of the 1v1 movement records on: the row
-- movement_evidence_accept of runtime_settings holds '1'. The route of
-- migration 477 then stores a record that it takes; before, it answers 404
-- movement_evidence_off to a caller whose session it accepts. /mod-version
-- states 1 for these records, as a rule within 15 seconds in each api process,
-- and a client from 1.42.0 on then sends them. Older clients send none.
--
-- DATA ONLY, in 507's form: one statement that writes and one check block
-- that writes nothing. No table, column, index or function changes.
--
-- DEPLOY ORDER: THE API FIRST. After 477, whose table the route writes, and
-- after two builds that are verified on both boxes: the one that has the route
-- (set 5) and the one whose /mod-version states movement_evidence. It runs in
-- the landing that brings the second one, behind its api (post_code_sql of the
-- release tool), though its number is below 523's, which runs in front of it.
-- Rollback: rollback_521_movement_evidence_on.sql.
--
-- WHAT IT DOES ON EACH STATE, in one transaction:
--   * No row: the row is made with '1'.
--   * The row holds another value than '1': it holds '1' afterwards, and
--     updated_at is the time of this transaction. The old value is not kept.
--   * The row holds '1' (this file ran before): nothing is written,
--     updated_at included.
--   * The row does not hold '1' when the check block reads it: the block
--     raises, the transaction fails and nothing is written.
--
-- WHAT IT LEAVES. The team switch team_evidence_accept is not touched. 477 run
-- again writes no row, so it keeps this value. rollback_477 takes the table
-- away and leaves the row: this file's rollback runs before it.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

INSERT INTO runtime_settings (key, value)
VALUES ('movement_evidence_accept', '1')
ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()
 WHERE runtime_settings.value IS DISTINCT FROM EXCLUDED.value;

DO $$
DECLARE
    v_value text;
BEGIN
    SELECT value INTO v_value
      FROM runtime_settings
     WHERE key = 'movement_evidence_accept';
    IF NOT FOUND THEN
        RAISE EXCEPTION '521: this database holds no row movement_evidence_accept';
    ELSIF v_value <> '1' THEN
        RAISE EXCEPTION '521: the row movement_evidence_accept does not hold 1';
    END IF;
END
$$;

COMMIT;
