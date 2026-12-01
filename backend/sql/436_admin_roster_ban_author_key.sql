-- 436_admin_roster_ban_author_key.sql
--
-- WHAT. Drops the foreign key player_bans.banned_by_steam_id ->
-- admin_users.steam_id (migration 028, no delete action), found BY ITS
-- DISCOVERED NAME, as migration 192 dropped admin_actions' key to the same
-- table: every foreign key of player_bans that references admin_users.
--
-- WHY (ROSTER-OWNER-1, F1). With the key in place an account that ever
-- wrote a ban cannot leave the admin list: its row's DELETE is refused by
-- the key. The owner's remove route and an account deletion both delete
-- that row. A ban's author is a record of who acted, not of who is on the
-- list now (192's second reason). An account deletion then gives both ban
-- author columns the deletion's tombstone, as it gives admin_actions'.
--
-- DEPLOY ORDER: THIS FILE FIRST, before the build that holds the owner
-- routes and the deletion's statements; the build that is live runs
-- unchanged on the schema it leaves (no code reads the key). Rollback:
-- rollback_436_admin_roster_ban_author_key.sql.
--
-- NAMES. The table names carry no schema: the session's search path decides
-- which tables they are, as in 435. Each of the two reads of the catalog
-- below compares the key's two relations with 'player_bans'::regclass and
-- 'admin_users'::regclass: the relations that path resolves, the same ones
-- the ALTER names, so a pair of tables of the same names in another schema
-- is never read (ro-r1 B6). Each comparison is of oid with oid, which
-- pg_catalog's own operator decides (learning #1236).
--
-- WHAT IT DOES ON EACH STATE, in one transaction:
--   * The key stands (one or more such keys): each is dropped, a NOTICE
--     names it.
--   * No such key: nothing is changed. A second application changes nothing.
--   * The check block after it finds such a key still standing: it raises,
--     the transaction fails, and nothing is changed.
--
-- FORM (learning #1072, as 435): BEGIN, four SET LOCAL lines, the drop
-- block, the check block, COMMIT. BOUNDED, each from its own SET LOCAL line
-- on: each lock wait (the drop's locks on player_bans and admin_users), by
-- lock_timeout (5 s); each statement, by statement_timeout (25 s); each
-- pause between two statements, by idle_in_transaction_session_timeout
-- (5 s). NOT BOUNDED: the COMMIT's own local completion, which no setting
-- covers; synchronous_commit = local keeps it from waiting on any standby.
-- A setting that expires rolls the whole file back. No row is read or
-- written: dropping a foreign key validates nothing.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $$
DECLARE
    c RECORD;
BEGIN
    FOR c IN
        SELECT con.conname
          FROM pg_constraint con
         WHERE con.contype = 'f'
           AND con.conrelid  = 'player_bans'::regclass::oid
           AND con.confrelid = 'admin_users'::regclass::oid
    LOOP
        EXECUTE format('ALTER TABLE player_bans DROP CONSTRAINT %I', c.conname);
        RAISE NOTICE '436: dropped FK player_bans.%', c.conname;
    END LOOP;
END $$;

DO $$
BEGIN
    IF EXISTS (SELECT 1
                 FROM pg_constraint con
                WHERE con.contype = 'f'
                  AND con.conrelid  = 'player_bans'::regclass::oid
                  AND con.confrelid = 'admin_users'::regclass::oid) THEN
        RAISE EXCEPTION '436: a foreign key of player_bans to admin_users still stands';
    END IF;
END $$;

COMMIT;
