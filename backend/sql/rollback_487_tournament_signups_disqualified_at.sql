-- rollback_487_tournament_signups_disqualified_at.sql
--
-- Takes away what 487 made. ONLY after the api that names the columns is gone
-- from both boxes. What is lost: which seats went out by a ban; from then on
-- the no-show count takes them as missed. And when and where a pair last sat
-- down to a tournament's series.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

ALTER TABLE tournament_signups DROP COLUMN IF EXISTS disqualified_at;

COMMIT;

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

ALTER TABLE ranked_series DROP COLUMN IF EXISTS sat_down_rooms;

COMMIT;
