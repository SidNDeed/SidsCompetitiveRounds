-- 475_team_evidence_games.sql
--
-- WHAT. The step that ties a stored team record (440) to its 2v2 or FFA game:
--
--   team_evidence_games  one row per ranked 2v2 or FFA game the evidence worker
--                        looked at. seen holds, per player, mod_version,
--                        mod_seen_at and last_seen as last seen by the server
--                        when the row was made (first_seen_at), not as they were
--                        in the game. states holds, per player and kind of
--                        record, given, twice, or why the record is not there.
--                        The ids inside seen, states, faults and judged are
--                        players.id, never a Steam id. The account deletion
--                        (main.delete_player_data) keeps the players row and
--                        clears what names the person in it, so it leaves
--                        these rows, as it leaves team_evidence (440) and the
--                        1v1 evidence. Rows go after a year.
--   rule_pair            which rules of a review rule set revision may judge
--                        these games pair by pair, and how. It starts empty, so
--                        nothing is judged until a private list is imported
--                        (rule_pair.import_rule_pair). need and most are levels:
--                        they stand in no file of this repository.
--   team_evidence        gains lists_purged_at and three indexes: untied records by
--                        time, tied ones by game, and all by room. The room is the
--                        key without its last _ and six digits, as in
--                        team_attach.ROOM (a test holds the two equal).
--
-- match_table, match_id and attached_at of team_evidence, and attached of
-- team_evidence_others, are filled by the worker from now on. No row that
-- stands is changed here. seat_evidence_findings is not touched: 472 already
-- takes a finding of these games.
--
-- Requires 440 and 472.
--
-- DEPLOY ORDER: THIS FILE FIRST, then the api. An older api never names what
-- this file adds.
--
-- RE-RUNS. Every step on team_evidence stands behind a look at the catalog, so
-- a second run issues none of them and takes no lock on it.
--
-- UNCONDITIONAL WORK, NAMED: outside those guards every run issues
-- CREATE TABLE IF NOT EXISTS for this file's own two tables, which does
-- nothing once they stand.
--
-- LOCKS. team_evidence ACCESS EXCLUSIVE from the first run's ALTER to COMMIT: a
-- record sent meanwhile waits. The column has no default (no rewrite), and the
-- indexes are built over a table that no released client writes yet.
-- lock_timeout bounds only the wait (5 s); the hold before COMMIT is bounded by
-- statement_timeout plus idle_in_transaction_session_timeout: 25 s + 5 s = 30 s.
-- The COMMIT's own local completion is outside every timeout, and
-- synchronous_commit = local keeps it from waiting for a standby.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $m475$
DECLARE
  ev regclass := to_regclass(format('%I.team_evidence', current_schema()));
BEGIN
  IF ev IS NULL THEN
    RAISE EXCEPTION '475: team_evidence is missing (440 comes first)';
  END IF;

  CREATE TABLE IF NOT EXISTS team_evidence_games (
      mode             VARCHAR(4)  NOT NULL CHECK (mode IN ('2v2', 'ffa')),
      game_id          UUID        NOT NULL,
      record_key       VARCHAR(80) NULL,
      ended_at         TIMESTAMPTZ NOT NULL,
      first_seen_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
      seen             JSONB       NOT NULL DEFAULT '{}'::jsonb,
      states           JSONB       NULL,
      faults           JSONB       NOT NULL DEFAULT '[]'::jsonb,
      late_over        BOOLEAN     NOT NULL DEFAULT false,
      signature        CHAR(64)    NULL,
      judged_signature CHAR(64)    NULL,
      evaluated_rev    VARCHAR(40) NULL,
      judged           JSONB       NULL,
      pools_missing    TEXT[]      NOT NULL DEFAULT '{}',
      processed_at     TIMESTAMPTZ NULL,
      judged_at        TIMESTAMPTZ NULL,
      retry_at         TIMESTAMPTZ NULL,
      finalized_at     TIMESTAMPTZ NULL,
      CONSTRAINT team_evidence_games_pk PRIMARY KEY (mode, game_id)
  );
  CREATE TABLE IF NOT EXISTS rule_pair (
      rules_rev   VARCHAR(16)      NOT NULL,
      rule_id     VARCHAR(16)      NOT NULL,
      mode        VARCHAR(4)       NOT NULL CHECK (mode IN ('2v2', 'ffa')),
      kind        VARCHAR(8)       NOT NULL CHECK (kind IN ('card', 'combat')),
      about       VARCHAR(8)       NOT NULL CHECK (about IN ('owner', 'partner')),
      need        SMALLINT         NOT NULL CHECK (need BETWEEN 0 AND 9),
      most        DOUBLE PRECISION NOT NULL CHECK (most > 0 AND most <= 1),
      imported_at TIMESTAMPTZ      NOT NULL DEFAULT now(),
      CONSTRAINT rule_pair_pk PRIMARY KEY (rules_rev, rule_id, mode)
  );

  IF NOT EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid = ev AND attname = 'lists_purged_at'
                    AND NOT attisdropped) THEN
    ALTER TABLE team_evidence ADD COLUMN lists_purged_at TIMESTAMPTZ NULL;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid
                  WHERE i.indrelid = ev AND c.relname = 'ix_team_evidence_unattached') THEN
    CREATE INDEX ix_team_evidence_unattached ON team_evidence (received_at)
        WHERE match_id IS NULL;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid
                  WHERE i.indrelid = ev AND c.relname = 'ix_team_evidence_match') THEN
    CREATE INDEX ix_team_evidence_match ON team_evidence (match_id)
        WHERE match_id IS NOT NULL;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid
                  WHERE i.indrelid = ev AND c.relname = 'ix_team_evidence_room') THEN
    CREATE INDEX ix_team_evidence_room ON team_evidence (left(evidence_key, -7));
  END IF;
END $m475$;

COMMIT;
