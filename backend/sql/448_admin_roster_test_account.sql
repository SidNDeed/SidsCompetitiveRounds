-- 448_admin_roster_test_account.sql
--
-- WHAT. Enters the test seat's account on the admin roster (table
-- admin_users), so that the mod's admin views can be checked in the game on
-- that machine, and appends the moderator log's row of it (admin_actions),
-- column for column what the admin list's add route writes (main.py,
-- admin_roster_add and _modlog_write: actor the granting account, action
-- admin_add, target and affected players the new account, details {}, no
-- reason, match or series).
--
-- DATA ONLY, in 435's form: one statement that writes and one check block
-- that writes nothing. 435's header says what the lock and the settings
-- bound.
--
-- DEPLOY ORDER: THIS FILE FIRST and alone: it ships with no code change.
-- After 420, whose two columns of admin_actions it writes. Rollback:
-- rollback_448_admin_roster_test_account.sql.
--
-- WHAT IT DOES ON EACH STATE, in one transaction:
--   * No players row of the account (a fresh schema, a test chain): nothing
--     is written and a NOTICE says so.
--   * The players row stands, is not a deleted account, and has no roster
--     row: one roster row and one log row are written.
--   * The account has a roster row already: it is kept as it is and no log
--     row is written, so a second application writes nothing.
--   * The players row stands and the roster does not then hold exactly one
--     row for it as a not-deleted account, or the row is this file's own and
--     the log holds no admin_add of the account: the check block raises and
--     nothing is written.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

WITH added AS (
    INSERT INTO admin_users (steam_id, granted_by_steam_id, notes)
    SELECT p.steam_id,
           '76561198040410653',
           'test account for the in-game check of admin views'
      FROM players p
     WHERE p.steam_id = '76561198709950406'
       AND p.deleted_at IS NULL
       FOR SHARE OF p
    ON CONFLICT (steam_id) DO NOTHING
    RETURNING steam_id, granted_by_steam_id
)
INSERT INTO admin_actions (admin_steam_id, action, target_steam_id, target_match_id,
                           target_series_id, details, affected_steam_ids, reason)
SELECT a.granted_by_steam_id, 'admin_add', a.steam_id, NULL,
       NULL, '{}'::jsonb, ARRAY[a.steam_id]::text[], NULL
  FROM added a;

DO $$
DECLARE
    v_sid CONSTANT text := '76561198709950406';
    v_players integer;
    v_roster integer;
    v_unlogged integer;
BEGIN
    SELECT count(*) INTO v_players
      FROM players p
     WHERE p.steam_id = v_sid;
    IF v_players = 0 THEN
        RAISE NOTICE '448: this database holds no players row of the test account; nothing was written';
        RETURN;
    END IF;
    SELECT count(*) INTO v_roster
      FROM admin_users a
      JOIN players p ON p.steam_id = a.steam_id
     WHERE p.steam_id = v_sid
       AND p.deleted_at IS NULL;
    IF v_roster <> 1 THEN
        RAISE EXCEPTION '448: the players row stands and the roster does not hold exactly one row for it as a not-deleted account';
    END IF;
    SELECT count(*) INTO v_unlogged
      FROM admin_users a
     WHERE a.steam_id = v_sid
       AND a.notes = 'test account for the in-game check of admin views'
       AND NOT EXISTS (SELECT 1 FROM admin_actions l
                        WHERE l.action = 'admin_add' AND l.target_steam_id = a.steam_id);
    IF v_unlogged <> 0 THEN
        RAISE EXCEPTION '448: the roster row is this file''s own and the moderator log holds no admin_add of the account';
    END IF;
END
$$;

COMMIT;
