-- rollback_518_deleted_account_open_series.sql
--
-- WHAT. Reverses migration 518: the series it abandoned stand 'active' again,
-- without the time and the reason it wrote. It knows them by that reason. A
-- row that was invalidated before 518 kept its own reason and stays
-- 'abandoned'.
--
-- ORDER: the api goes back first. The api of 518's build ends an active
-- series of a deleted account by the rule of play, so it would end these.
--
-- FORM: BEGIN, the four SET LOCAL lines of 518, one statement, COMMIT. A
-- second run changes nothing.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

UPDATE ranked_series
   SET status = 'active', invalidated_at = NULL, invalidation_reason = NULL
 WHERE status = 'abandoned' AND invalidation_reason = 'member_deleted_before_518';

COMMIT;
