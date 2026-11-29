-- 435_admin_roster_grant.sql
--
-- WHAT. Enters ONE more account on the admin roster (table admin_users).
-- The account is named by its ROW: the players row of one internal id. The
-- file reads the account's number from that row and holds no number of it.
-- The one account number this file holds is the maintainer's own, written
-- as the new row's author (migration 232 holds the same literal).
--
-- DATA ONLY. One INSERT into admin_users and one check block that
-- writes nothing. No table, column, index or function changes. The INSERT's
-- read takes a row lock on the one players row (THE LOCK below).
--
-- DEPLOY ORDER: THIS FILE FIRST and alone: it ships with no code change and
-- runs under the build that is live. Rollback:
-- rollback_435_admin_roster_grant.sql.
--
-- NAMES. The table names carry no schema: the session's search path decides
-- which tables they are. A harness that replays the numbered files into a
-- schema of its own therefore reaches its own tables.
--
-- EFFECT. Where this file wrote the roster row and that row's account
-- number is of the accepted form: main.py's _is_admin_roster reads the
-- roster table in the call itself, so a check of that account made through
-- it finds the row when the snapshot it reads with includes this file's
-- commit and no later change to the row. A transaction that fixed its
-- snapshot before the commit (the triage reads run REPEATABLE READ) reads
-- without this file's commit, and so does the standby before it has replayed
-- the commit: this file says nothing of what such a read finds. Where a
-- check finds the row, the roster's part of that check is met. A check
-- built on main.py's _is_admin also refuses
-- an account under an active ban. A route that also requires the request's
-- admin signature (main.py, _verify_admin_hmac) requires the server's admin
-- secret as well, which the maintainer hands over outside this repository;
-- a route that asks no admin signature does not. Each route's other
-- requirements stand as they are.
--
-- WHAT IT DOES ON EACH STATE, in one transaction:
--   * No players row of that id (a fresh schema, a test chain): nothing is written,
--     a NOTICE says so, and the file ends normally.
--   * The players row stands, is not a deleted account, and its account has
--     no roster row: one roster row is written.
--   * Its account has a roster row already (this file's own or an older
--     one): that row is kept exactly as it is. A second application of this
--     file therefore writes nothing.
--   * The players row stands when the check block reads it and the roster
--     does not then hold exactly one row for a not-deleted account of it (a
--     deleted account's row is one such case): the check block raises, the
--     transaction fails, and nothing is written.
--
-- THE LOCK. Where the INSERT finds the players row (not a deleted
-- account's), it reads it FOR SHARE. From that read until this file's
-- transaction ends no other transaction can change or remove the row, so an
-- account deletion cannot rewrite it before then. Where a deletion has
-- rewritten the row and not yet ended, the INSERT waits for it, at most
-- lock_timeout: if the deletion commits, this file's transaction fails and
-- nothing is written; if it rolls back, the INSERT goes on. Where the INSERT
-- finds no such row, this paragraph claims nothing about a players row of
-- that id that another transaction commits afterwards.
--
-- FORM (learning #1072): BEGIN, four SET LOCAL lines, the INSERT, the check
-- block, COMMIT. BOUNDED, each from its own SET LOCAL line on: each lock
-- wait, by lock_timeout (5 s); the INSERT and the check block, each by
-- statement_timeout (25 s); each pause between two statements, by
-- idle_in_transaction_session_timeout (5 s). Before its line has run a
-- setting keeps the value it had; the lines before the INSERT take no lock
-- on a table or a row. PostgreSQL 16 has no limit for a whole transaction,
-- and none is claimed. NOT
-- BOUNDED: the COMMIT's own local completion (the WAL flush and the
-- transaction-status write), which no setting covers; synchronous_commit =
-- local keeps it from waiting on any standby. A setting that expires rolls
-- the whole file back.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

INSERT INTO admin_users (steam_id, granted_by_steam_id, notes)
SELECT p.steam_id,
       '76561198040410653',
       'Trusted moderator (migration 435) - ' || p.display_name
  FROM players p
 WHERE p.id = '5cee2719-e232-4788-89f1-5c2120fff170'::uuid
   AND p.deleted_at IS NULL
   FOR SHARE OF p
ON CONFLICT (steam_id) DO NOTHING;

DO $$
DECLARE
    v_id CONSTANT uuid := '5cee2719-e232-4788-89f1-5c2120fff170'::uuid;
    v_players integer;
    v_roster integer;
BEGIN
    SELECT count(*) INTO v_players
      FROM players p
     WHERE p.id = v_id;
    IF v_players = 0 THEN
        RAISE NOTICE '435: this database holds no players row of the internal id; nothing was written';
        RETURN;
    END IF;
    SELECT count(*) INTO v_roster
      FROM admin_users a
      JOIN players p ON p.steam_id = a.steam_id
     WHERE p.id = v_id
       AND p.deleted_at IS NULL;
    IF v_roster <> 1 THEN
        RAISE EXCEPTION '435: the players row stands and the roster does not hold exactly one row for a not-deleted account of it';
    END IF;
END
$$;

COMMIT;
