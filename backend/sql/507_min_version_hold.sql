-- 507_min_version_hold.sql
--
-- WHAT. Holds the raise of the lowest allowed client version until
-- 2027-01-06 08:00 UTC: the row min_mod_version_hold_until of
-- runtime_settings holds that time. While it lies ahead, a pass of the api's
-- loop min_version_autoraise_loop raises nothing, also when the players on
-- the newest version are enough for a raise. The lowest allowed version stays
-- what it is, and nobody is asked to update who was not asked before.
--
-- DATA ONLY, in 491's form: one statement that writes and one check block
-- that writes nothing. No table, column, index or function changes.
--
-- DEPLOY ORDER: THE API FIRST. The build that reads this row (small batch 1)
-- is on both boxes before it, and this file is on both boxes before the build
-- that names client 1.41.1 the newest. An older build does not read the row.
-- It ships alone, with no code change. Rollback:
-- rollback_507_min_version_hold.sql.
--
-- WHAT IT DOES ON EACH STATE, in one transaction:
--   * No row: the row is made with this time.
--   * The row holds another value: it holds this time afterwards, and
--     updated_at is the time of this transaction. The old value is not kept.
--   * The row holds exactly this time (this file ran before): nothing is
--     written, updated_at included.
--   * The row does not hold this time when the check block reads it: the
--     block raises, the transaction fails and nothing is written.
--
-- THE VALUE is a time with its offset (the Z). The api reads a time without
-- an offset as no time: it raises nothing then either, and writes a warning
-- instead of the end of the hold.
--
-- RUN IT ONCE. When a later migration or a person has set another end, a
-- second run of this file puts this one back.
--
-- WHAT IT LEAVES. The row min_mod_version, the stored lowest allowed version,
-- is not touched. After the time has passed the row stays and holds nothing.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

INSERT INTO runtime_settings (key, value)
VALUES ('min_mod_version_hold_until', '2027-01-06T08:00:00Z')
ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()
 WHERE runtime_settings.value IS DISTINCT FROM EXCLUDED.value;

DO $$
DECLARE
    v_value text;
BEGIN
    SELECT value INTO v_value
      FROM runtime_settings
     WHERE key = 'min_mod_version_hold_until';
    IF NOT FOUND THEN
        RAISE EXCEPTION '507: this database holds no row min_mod_version_hold_until';
    ELSIF v_value <> '2027-01-06T08:00:00Z' THEN
        RAISE EXCEPTION '507: the row min_mod_version_hold_until does not hold the time of this file';
    END IF;
END
$$;

COMMIT;
