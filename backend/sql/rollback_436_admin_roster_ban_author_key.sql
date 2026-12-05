-- rollback_436_admin_roster_ban_author_key.sql
--
-- WHAT. Restores migration 028's foreign key player_bans.banned_by_steam_id
-- -> admin_users.steam_id under its default name,
-- player_bans_banned_by_steam_id_fkey, NOT VALID, when player_bans holds no
-- foreign key to admin_users. Where one stands (436 never ran, or this file
-- ran before) nothing is changed: a second run changes nothing.
--
-- NAMES. As in 436: the tables are the ones the session's search path
-- resolves, and the read compares the key's two relations with
-- 'player_bans'::regclass and 'admin_users'::regclass, the relations the
-- ALTER names; a pair of tables of the same names in another schema is
-- never read (ro-r1 B6). Each comparison is of oid with oid (learning #1236).
--
-- NOT VALID. The key checks every row written or changed from this file's
-- commit on, as 028's did. Rows that stood before are not read: an
-- account removed from the list by the owner's route, and a deleted
-- account's tombstone, may stand in banned_by_steam_id after 436, and a
-- validated key would refuse this file. The build before 436's writes no
-- such value, so it runs unchanged on the restored key. Making the key
-- VALID (ALTER TABLE player_bans VALIDATE CONSTRAINT ...) is a separate
-- step, possible only once every author stands on the list again.
--
-- WHEN. Only together with the build before ROSTER-OWNER-1's: under the
-- restored key that build's account deletion runs as before, and the owner
-- routes and the deletion's statements of the later build would be refused
-- for an account that wrote a ban.
--
-- FORM (learning #1072): BEGIN, the four SET LOCAL lines of 435 and 436, the
-- block, COMMIT; 436's header says what those settings bound. Adding a
-- NOT VALID key reads no row.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1
                     FROM pg_constraint con
                    WHERE con.contype = 'f'
                      AND con.conrelid  = 'player_bans'::regclass::oid
                      AND con.confrelid = 'admin_users'::regclass::oid) THEN
        ALTER TABLE player_bans ADD CONSTRAINT player_bans_banned_by_steam_id_fkey
            FOREIGN KEY (banned_by_steam_id) REFERENCES admin_users(steam_id) NOT VALID;
        RAISE NOTICE 'rollback_436: player_bans_banned_by_steam_id_fkey restored NOT VALID';
    END IF;
END $$;

COMMIT;
