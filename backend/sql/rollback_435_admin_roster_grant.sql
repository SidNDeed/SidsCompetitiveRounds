-- rollback_435_admin_roster_grant.sql
--
-- WHAT. Takes migration 435's row off the admin roster (table admin_users):
-- the row whose notes begin with the marker text 435 writes. A roster row
-- that stood before 435 was kept by 435 as it was, does not carry the
-- marker, and is not touched here. A row whose notes were rewritten by hand
-- after 435 so that they no longer begin with the marker is not touched
-- either.
--
-- DATA ONLY. One DELETE. A second run deletes nothing. The table name
-- carries no schema, as in 435: the session's search path decides. FORM
-- (learning #1072): BEGIN, the four SET LOCAL lines of 435, the DELETE,
-- COMMIT; 435's header says what those settings bound and what they do not.
--
-- WHEN IT IS REFUSED. Ban rows name their author by a foreign key to the
-- roster (player_bans.banned_by_steam_id, no delete action). Once the
-- account has written a ban, this DELETE is refused by that key, the
-- transaction fails, and nothing changes: taking such an account off the
-- roster is then the maintainer's decision, not this file's.
--
-- EFFECT. Where this file deleted 435's row and that row's account number
-- is of the accepted form: main.py's _is_admin_roster reads the roster table
-- in the call itself, so a check of that account made through it finds no
-- roster row when the snapshot it reads with includes this file's commit and
-- no later roster row of that account. A transaction that fixed its snapshot
-- before the commit (the triage reads run REPEATABLE READ) reads without
-- this file's commit, and so does the standby before it has replayed the
-- commit: this file says nothing of what such a read finds.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DELETE FROM admin_users
 WHERE notes LIKE 'Trusted moderator (migration 435) - %';

COMMIT;
