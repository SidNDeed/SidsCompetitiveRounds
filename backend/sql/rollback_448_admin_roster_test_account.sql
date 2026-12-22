-- rollback_448_admin_roster_test_account.sql
--
-- WHAT. Takes migration 448's row off the admin roster (table admin_users):
-- the test account's row when it still carries the notes 448 writes; and,
-- when a row left, appends the moderator log's admin_remove of it, as the
-- admin list's remove route does (main.py, admin_roster_remove). The log's
-- admin_add row stays: the log is a history.
--
-- DATA ONLY. One statement, in 448's form. A second run writes nothing.
-- Where the account has a log row or a ban of its own as the actor and a
-- foreign key to the roster still stands on it, the key refuses the DELETE,
-- the transaction fails and nothing changes.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

WITH gone AS (
    DELETE FROM admin_users
     WHERE steam_id = '76561198709950406'
       AND notes = 'test account for the in-game check of admin views'
    RETURNING steam_id
)
INSERT INTO admin_actions (admin_steam_id, action, target_steam_id, target_match_id,
                           target_series_id, details, affected_steam_ids, reason)
SELECT '76561198040410653', 'admin_remove', g.steam_id, NULL,
       NULL, '{}'::jsonb, ARRAY[g.steam_id]::text[], NULL
  FROM gone g;

COMMIT;
