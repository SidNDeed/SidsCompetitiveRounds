-- 440_team_evidence.sql
--
-- WHAT. Team-game evidence, server half (slice A1 of the cheat-cover lane):
-- two new tables, and no data. No existing table, column, constraint or row
-- is changed; the match tables and the 7-field match HMAC are untouched.
--
--   team_evidence           one signed record per (kind, evidence key, seat),
--                           the first one kept. A later record for the same
--                           three with another canon_digest is refused, and
--                           stamps conflict_at / conflict_kind on this row
--                           once. kind: seat, card, combat, identity_clock,
--                           movement. mode: 2v2, 1v2, ffa. digest is the
--                           sha256 of the record's bytes; canon_digest the
--                           sha256 of the whole signed canonical, which
--                           decides whether a repeat is the same record.
--                           match_table, match_id and attached_at stay NULL
--                           until a later part of the slice attaches records
--                           to their game row; no foreign key on match_id,
--                           because it names a row of one of three tables.
--   team_evidence_others    one row per other fighter of a record, by slot
--                           1..9 (slot 0 is the seat itself). other_player_id
--                           is NULL when the Steam id names no player.
--                           attached stays NULL until the attach.
--
-- Player references take players.id's type, UUID. A seat's account deletion
-- removes its records (ON DELETE CASCADE); an other's leaves the row with a
-- NULL id (ON DELETE SET NULL).
--
-- DEPLOY ORDER: THIS FILE FIRST, then the api. An api deployed first answers
-- 500 on the team-evidence routes until this file lands; no other route
-- reads these tables.
-- Re-runnable: IF NOT EXISTS throughout; a second run changes nothing.
-- Locks: two CREATE TABLE statements on new names, plus the SHARE ROW
-- EXCLUSIVE lock each foreign key takes on players for the moment of its
-- creation; lock_timeout bounds that wait.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

CREATE TABLE IF NOT EXISTS team_evidence (
    id             BIGSERIAL   PRIMARY KEY,
    kind           VARCHAR(16) NOT NULL
                   CHECK (kind IN ('seat', 'card', 'combat', 'identity_clock', 'movement')),
    mode           VARCHAR(4)  NOT NULL CHECK (mode IN ('2v2', '1v2', 'ffa')),
    evidence_key   VARCHAR(60) NOT NULL,
    seat_player_id UUID        NOT NULL REFERENCES players(id) ON DELETE CASCADE,
    n_others       SMALLINT    NOT NULL CHECK (n_others BETWEEN 1 AND 9),
    payload        JSONB       NOT NULL,
    digest         CHAR(64)    NOT NULL,
    canon_digest   CHAR(64)    NOT NULL,
    n_bytes        INT         NOT NULL,
    received_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    match_table    VARCHAR(16) NULL
                   CHECK (match_table IN ('team_matches', 'ovt_matches', 'ffa_matches')),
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
    other_player_id UUID     NULL REFERENCES players(id) ON DELETE SET NULL,
    attached        BOOLEAN  NULL,
    PRIMARY KEY (evidence_id, slot)
);

-- An account's other-part rows, for its deletion's SET NULL.
CREATE INDEX IF NOT EXISTS ix_team_evidence_others_player
    ON team_evidence_others (other_player_id);

COMMIT;
