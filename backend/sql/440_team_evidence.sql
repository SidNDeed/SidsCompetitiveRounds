-- 440_team_evidence.sql
--
-- WHAT. Team-game evidence, server half (slice A1 of the cheat-cover lane):
-- two new tables, and one row of runtime_settings, the switch below. No
-- existing table, column, constraint or row is changed; the match tables and
-- the 7-field match HMAC are untouched.
--
--   team_evidence           one signed record per (kind, evidence key, seat),
--                           the first one kept. A later record for the same
--                           three with another canon_digest is refused, and
--                           stamps conflict_at / conflict_kind on this row
--                           once. kind: seat, card, combat, identity_clock,
--                           movement. mode: 2v2, ffa. digest is the
--                           sha256 of the record's bytes; canon_digest the
--                           sha256 of the whole signed canonical, which
--                           decides whether a repeat is the same record.
--                           match_table, match_id and attached_at stay NULL
--                           until a later part of the slice attaches records
--                           to their game row; no foreign key on match_id,
--                           because it names a row of one of two tables.
--   team_evidence_others    one row per other fighter of a record, by slot
--                           1..9 (slot 0 is the seat itself). other_player_id
--                           is NULL when the Steam id names no player.
--                           attached stays NULL until the attach.
--   runtime_settings        team_evidence_accept = '0': the routes answer 503
--                           and store nothing until an operator sets it to
--                           '1'. A row that stands already is left as it is.
--
-- Player references take players.id's type, UUID. The account deletion a
-- player asks for (main.delete_player_data) keeps the players row and clears
-- what names the person in it, so it removes no row of these two tables, as
-- with the 1v1 evidence tables. Only a DELETE of a players row reaches the two
-- keys: the seat's records go with it (ON DELETE CASCADE), and an other's slot
-- stays with a NULL id (ON DELETE SET NULL).
--
-- DEPLOY ORDER: THIS FILE FIRST, then the api. An api deployed first reads
-- the absent switch as off and answers 503 on the team-evidence routes; no
-- other route reads these tables. Never set the switch to '1' before this
-- file has landed.
-- Re-runnable: IF NOT EXISTS throughout, and each key to players is added
-- only when pg_constraint does not hold it yet; a second run changes nothing
-- and takes no lock on players.
--
-- UNCONDITIONAL WORK, NAMED: outside the guards on the two keys every run
-- issues CREATE TABLE IF NOT EXISTS, CREATE INDEX IF NOT EXISTS and
-- INSERT INTO, for this file's own two tables and the switch's row, and none
-- of them writes anything once these stand. CREATE INDEX takes SHARE on its
-- table before it looks for the name, so a record sent during a second run
-- waits for its COMMIT.
--
-- FORM (lesson 1072): BEGIN, the four SET LOCAL lines, ONE DO block, COMMIT.
--
-- LOCKS. Inside the DO block every statement that touches only this file's
-- own two tables comes first; the two keys to players (ALTER TABLE ... ADD
-- CONSTRAINT ... REFERENCES players) are its last two statements. Adding a
-- key takes SHARE ROW EXCLUSIVE on players, which waits behind writes of
-- players already running and holds up new writes of players from then on.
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
    CREATE TABLE IF NOT EXISTS team_evidence (
        id             BIGSERIAL   PRIMARY KEY,
        kind           VARCHAR(16) NOT NULL
                       CHECK (kind IN ('seat', 'card', 'combat', 'identity_clock', 'movement')),
        mode           VARCHAR(4)  NOT NULL CHECK (mode IN ('2v2', 'ffa')),
        evidence_key   VARCHAR(60) NOT NULL,
        seat_player_id UUID        NOT NULL,
        n_others       SMALLINT    NOT NULL CHECK (n_others BETWEEN 1 AND 9),
        payload        JSONB       NOT NULL,
        digest         CHAR(64)    NOT NULL,
        canon_digest   CHAR(64)    NOT NULL,
        n_bytes        INT         NOT NULL,
        received_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
        match_table    VARCHAR(16) NULL
                       CHECK (match_table IN ('team_matches', 'ffa_matches')),
        match_id       UUID        NULL,
        attached_at    TIMESTAMPTZ NULL,
        conflict_at    TIMESTAMPTZ NULL,
        conflict_kind  VARCHAR(8)  NULL CHECK (conflict_kind IN ('others', 'payload')),
        CONSTRAINT uq_team_evidence_kind_key_seat UNIQUE (kind, evidence_key, seat_player_id)
    );

    -- The hourly cap's count reads (seat, kind, received_at).
    CREATE INDEX IF NOT EXISTS ix_team_evidence_seat_kind_received
        ON team_evidence (seat_player_id, kind, received_at);

    CREATE TABLE IF NOT EXISTS team_evidence_others (
        evidence_id     BIGINT   NOT NULL REFERENCES team_evidence(id) ON DELETE CASCADE,
        slot            SMALLINT NOT NULL CHECK (slot BETWEEN 1 AND 9),
        other_player_id UUID     NULL,
        attached        BOOLEAN  NULL,
        PRIMARY KEY (evidence_id, slot)
    );

    -- A player's slot rows, for the key's SET NULL.
    CREATE INDEX IF NOT EXISTS ix_team_evidence_others_player
        ON team_evidence_others (other_player_id);

    -- The switch lands off; a value an operator has set is kept.
    INSERT INTO runtime_settings (key, value) VALUES ('team_evidence_accept', '0')
        ON CONFLICT (key) DO NOTHING;

    -- The two keys to players, last (see LOCKS above).
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                   WHERE conname = 'team_evidence_seat_player_id_fkey'
                     AND conrelid = 'team_evidence'::regclass) THEN
        ALTER TABLE team_evidence ADD CONSTRAINT team_evidence_seat_player_id_fkey
            FOREIGN KEY (seat_player_id) REFERENCES players(id) ON DELETE CASCADE;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                   WHERE conname = 'team_evidence_others_other_player_id_fkey'
                     AND conrelid = 'team_evidence_others'::regclass) THEN
        ALTER TABLE team_evidence_others ADD CONSTRAINT team_evidence_others_other_player_id_fkey
            FOREIGN KEY (other_player_id) REFERENCES players(id) ON DELETE SET NULL;
    END IF;
END $$;

COMMIT;
