-- 438_room_exit_leaves.sql
--
-- WHAT. Two schema changes for LEAVE-FREE-1, and no data:
--
--   room_exit_leaves             NEW table: one row per confirmed leave of a
--                                seat from its room (the room-exit route of a
--                                2v2 series, and the 1v2 leave whose cause is
--                                in_room_exit). Columns: room_name (the
--                                series' photon_room_id, the base name the
--                                continuation compares), player_id (the
--                                leaver's players.id), mode ('team' or
--                                'ovt'), series_id (the series the leave
--                                named) and left_at.
--   room_exit_leaves_pkey        PRIMARY KEY (room_name, player_id): the
--                                continuation's check (a record for the room
--                                and a roster seat) and the hold-open check
--                                (a record for the room and the held seat).
--                                The writer inserts ON CONFLICT DO NOTHING on
--                                it, so a retried leave writes one row.
--   ix_room_exit_leaves_player   (player_id): account deletion's forget step
--                                deletes the account's rows by it.
--   queue_leases.away_pings      NEW column, INTEGER NOT NULL DEFAULT 0: the
--                                count of a seat's presence pings in a row
--                                that name no group, or another group, than
--                                its team or ovt lease. Written in the ping's
--                                own transaction, set back to 0 by that
--                                group's in_match ping and by every fresh
--                                acquire, and gone with the lease row.
--
-- No foreign key: account deletion keeps the players row (it anonymizes it),
-- and a key on players would lock that table for this file.
--
-- DEPLOY ORDER: THIS FILE FIRST, THE API SECOND.
-- -------------------------------------------------------------------
-- The api build carrying LEAVE-FREE-1 writes and reads the new table and the
-- new column. The previous api runs on the migrated schema unchanged: it never
-- names the table, and every queue_leases write it makes leaves the column at
-- its default. Rollback: rollback_438_room_exit_leaves.sql (the api first).
--
-- FORM (learnings #340 and #1072): BEGIN, four SET LOCAL lines, the
-- statements, the post-check block, COMMIT, so the file is one transaction
-- under any invocation. Every statement is IF NOT EXISTS, so a second run
-- changes nothing.
--
-- LOCKS. The new table and its index are created empty. The ADD COLUMN takes
-- queue_leases' ACCESS EXCLUSIVE lock for a catalog-only change (a constant
-- default on PostgreSQL 16 rewrites no row); lock_timeout bounds its wait at
-- 5 s, and past it the whole file rolls back with nothing changed and is
-- applied again.
--
-- HOLDING BOUND. Each statement by statement_timeout (25 s), each pause
-- between two statements by idle_in_transaction_session_timeout (5 s).
-- PostgreSQL 16 has no limit for a whole transaction, and none is claimed;
-- the COMMIT's own flush is covered by no setting, and synchronous_commit =
-- local keeps it on this server.
--
-- POST-CHECK. The last block reads the catalog back: the table with its five
-- columns, its key and its index, and the column with its type, NOT NULL and
-- default. Anything else aborts the file, naming what it found.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

CREATE TABLE IF NOT EXISTS room_exit_leaves (
    room_name  VARCHAR(64) NOT NULL,
    player_id  UUID        NOT NULL,
    mode       VARCHAR(8)  NOT NULL,
    series_id  UUID        NOT NULL,
    left_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT room_exit_leaves_pkey PRIMARY KEY (room_name, player_id),
    CONSTRAINT ck_room_exit_leaves_mode CHECK (mode IN ('team', 'ovt')),
    CONSTRAINT ck_room_exit_leaves_room CHECK (char_length(room_name) BETWEEN 1 AND 64)
);

CREATE INDEX IF NOT EXISTS ix_room_exit_leaves_player
    ON room_exit_leaves (player_id);

ALTER TABLE queue_leases
    ADD COLUMN IF NOT EXISTS away_pings INTEGER NOT NULL DEFAULT 0;

DO $m438check$
DECLARE
  v_cols    integer;
  v_pkey    integer;
  v_index   integer;
  v_away    integer;
BEGIN
  SELECT count(*) INTO v_cols
    FROM information_schema.columns
   WHERE table_schema = current_schema() AND table_name = 'room_exit_leaves'
     AND column_name IN ('room_name', 'player_id', 'mode', 'series_id', 'left_at')
     AND is_nullable = 'NO';
  SELECT count(*) INTO v_pkey
    FROM pg_constraint c
    JOIN pg_class t ON t.oid = c.conrelid
    JOIN pg_namespace n ON n.oid = t.relnamespace
   WHERE n.nspname = current_schema() AND t.relname = 'room_exit_leaves'
     AND c.conname = 'room_exit_leaves_pkey' AND c.contype = 'p';
  SELECT count(*) INTO v_index
    FROM pg_indexes
   WHERE schemaname = current_schema() AND tablename = 'room_exit_leaves'
     AND indexname = 'ix_room_exit_leaves_player';
  SELECT count(*) INTO v_away
    FROM information_schema.columns
   WHERE table_schema = current_schema() AND table_name = 'queue_leases'
     AND column_name = 'away_pings' AND data_type = 'integer'
     AND is_nullable = 'NO' AND column_default = '0';
  IF v_cols <> 5 OR v_pkey <> 1 OR v_index <> 1 OR v_away <> 1 THEN
    RAISE EXCEPTION '438: post-check: room_exit_leaves NOT NULL columns % of 5, key %, index %, queue_leases.away_pings %',
      v_cols, v_pkey, v_index, v_away;
  END IF;
END $m438check$;

COMMIT;
