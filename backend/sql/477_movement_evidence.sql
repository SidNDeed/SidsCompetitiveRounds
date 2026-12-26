-- 477_movement_evidence.sql
--
-- WHAT. 1v1 movement evidence, server half: one new table, and no data. No
-- existing table, column, constraint or row is changed; the match table and
-- the 7-field match HMAC are untouched.
--
--   movement_evidence       one signed record per (stable game key, seat), the
--                           first one kept. A later, different record for the
--                           same two is refused, and stamps conflict_at /
--                           conflict_kind on this row once. match_id is NULL
--                           until the api's retention pass finds the ranked
--                           match of the two seats whose photon_room_id is
--                           attach_key. No foreign key on match_id, as in the
--                           1v1 evidence game tables. lists_purged_at is NULL
--                           until the record's lists are taken out by age.
--
-- DEFAULTS. id (its sequence), payload_bytes (0) and received_at (now()). The
-- api writes payload_bytes on every insert. Every other NOT NULL column has no
-- default and is written by the api; the nullable columns start NULL.
--
-- THE SWITCH. The route stores only while runtime_settings holds
-- ('movement_evidence_accept', '1'). This file writes no such row, so the
-- route is off after it.
--
-- Player references take players.id's type, UUID. The account deletion a
-- player asks for (main.delete_player_data) keeps the players row and clears
-- what names the person in it, so it removes no row here, as with the other
-- evidence tables. Only a DELETE of a players row reaches the two keys: the
-- records that name the player go with it (ON DELETE CASCADE).
--
-- DEPLOY ORDER: THIS FILE FIRST, then the api. An api deployed first answers
-- the route as off and its retention pass does nothing without the table; the
-- switch is set only after this file.
-- Re-runnable: IF NOT EXISTS throughout, and each key to players is added only
-- when pg_constraint does not hold it yet; a second run changes nothing and
-- takes no lock on players.
--
-- UNCONDITIONAL WORK, NAMED: outside the guards on the two keys every run
-- issues CREATE TABLE IF NOT EXISTS and CREATE INDEX IF NOT EXISTS, for this
-- file's own table, and neither writes anything once these stand. CREATE INDEX
-- takes SHARE on the table before it looks for the name, so a record sent
-- during a second run waits for its COMMIT.
--
-- FORM (lesson 1072): BEGIN, the four SET LOCAL lines, ONE DO block, COMMIT.
--
-- LOCKS. Inside the DO block every statement that touches only this file's own
-- table comes first; the two keys to players (ALTER TABLE ... ADD CONSTRAINT
-- ... REFERENCES players) are its last two statements. Adding a key takes
-- SHARE ROW EXCLUSIVE on players, which waits behind writes of players already
-- running and holds up new writes of players from then on.
-- - The wait for that lock is bounded by lock_timeout, 5 s; new writes of
--   players queue behind the waiting statement for that long at most.
-- - The HOLD on players runs from the first key statement to the end of
--   COMMIT. Before COMMIT it is bounded by the two separate budgets: the DO
--   block is one statement under statement_timeout, and a runner that stops
--   before COMMIT is ended by idle_in_transaction_session_timeout, so the
--   holding bound is statement 25 s + idle 5 s = 30 s (PostgreSQL 16 has no
--   transaction_timeout).
-- - PostgreSQL disables the statement timer before it commits, so the
--   COMMIT is outside both budgets; synchronous_commit = local keeps it to
--   the primary's own WAL flush, and it never waits for a
--   standby's confirmation. Bound: 30 s plus that local flush, which no
--   setting bounds.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $$
BEGIN
    CREATE TABLE IF NOT EXISTS movement_evidence (
        id                 BIGSERIAL   PRIMARY KEY,
        stable_game_key    VARCHAR(60) NOT NULL,
        attach_key         VARCHAR(64) NOT NULL,
        seat_player_id     UUID        NOT NULL,
        other_player_id    UUID        NOT NULL,
        header_mod_version VARCHAR(16) NULL,
        payload            JSONB       NOT NULL,
        payload_sha256     VARCHAR(64) NOT NULL,
        payload_bytes      INTEGER     NOT NULL DEFAULT 0,
        match_id           UUID        NULL,
        conflict_at        TIMESTAMPTZ NULL,
        conflict_kind      VARCHAR(16) NULL
                           CHECK (conflict_kind IN ('attach_key', 'other_seat', 'payload')),
        lists_purged_at    TIMESTAMPTZ NULL,
        received_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
        CONSTRAINT movement_evidence_one_per_seat UNIQUE (stable_game_key, seat_player_id),
        CONSTRAINT movement_evidence_two_seats CHECK (seat_player_id <> other_player_id)
    );

    -- The hourly cap's count reads (seat, received_at).
    CREATE INDEX IF NOT EXISTS ix_movement_evidence_seat_time
        ON movement_evidence (seat_player_id, received_at);

    -- The attach and the expiry read the records without a match.
    CREATE INDEX IF NOT EXISTS ix_movement_evidence_unattached
        ON movement_evidence (received_at) WHERE match_id IS NULL;

    -- The two keys to players, last (see LOCKS above).
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                   WHERE conname = 'movement_evidence_seat_player_id_fkey'
                     AND conrelid = 'movement_evidence'::regclass) THEN
        ALTER TABLE movement_evidence ADD CONSTRAINT movement_evidence_seat_player_id_fkey
            FOREIGN KEY (seat_player_id) REFERENCES players(id) ON DELETE CASCADE;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                   WHERE conname = 'movement_evidence_other_player_id_fkey'
                     AND conrelid = 'movement_evidence'::regclass) THEN
        ALTER TABLE movement_evidence ADD CONSTRAINT movement_evidence_other_player_id_fkey
            FOREIGN KEY (other_player_id) REFERENCES players(id) ON DELETE CASCADE;
    END IF;
END $$;

COMMIT;
