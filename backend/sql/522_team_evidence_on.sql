-- 522_team_evidence_on.sql
--
-- WHAT. Turns the store of the team records on: the row team_evidence_accept
-- of runtime_settings holds '1', where migration 440 wrote '0'. The five
-- routes of the 2v2 and FFA records then store what they take; before, they
-- answer 503 team_evidence_off to a caller whose session they accept.
-- /mod-version adds 2 for these records to its movement_evidence once an
-- api process has read the row again: most often within 15 seconds, later
-- while its reads are slow or fail. The standby reads its own copy, so its
-- time counts from the replay there.
--
-- DATA ONLY, in 507's form: one statement that writes and one check block
-- that writes nothing. No table, column, index or function changes.
--
-- DEPLOY ORDER: THE API FIRST. The api that takes these records is live on both
-- boxes before this file. Also after 440, whose
-- row it changes, and after the build whose /mod-version states
-- movement_evidence. It ships alone, with no code change. Rollback:
-- rollback_522_team_evidence_on.sql.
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
-- WHAT IT LEAVES. The 1v1 switch movement_evidence_accept is not touched. 440
-- run again keeps a standing row, so it keeps this value. rollback_440 takes
-- the tables away and leaves the row: this file's rollback runs before it.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

INSERT INTO runtime_settings (key, value)
VALUES ('team_evidence_accept', '1')
ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()
 WHERE runtime_settings.value IS DISTINCT FROM EXCLUDED.value;

DO $$
DECLARE
    v_value text;
BEGIN
    SELECT value INTO v_value
      FROM runtime_settings
     WHERE key = 'team_evidence_accept';
    IF NOT FOUND THEN
        RAISE EXCEPTION '522: this database holds no row team_evidence_accept';
    ELSIF v_value <> '1' THEN
        RAISE EXCEPTION '522: the row team_evidence_accept does not hold 1';
    END IF;
END
$$;

COMMIT;
