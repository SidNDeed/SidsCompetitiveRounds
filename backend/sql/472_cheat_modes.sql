-- 472_cheat_modes.sql
--
-- WHAT. The review worker may judge ranked 2v2 and ranked FFA from the
-- counters the match tables already hold (team_match_telemetry,
-- ffa_match_players). This file lets a finding, and later a flag, name a game
-- of those two modes:
--
--   seat_evidence_findings  mode ('1v1' for every row that stands) and
--                           game_id (team_matches.id or ffa_matches.id); the
--                           domain gains 'mode'. A row of a mode names its
--                           game in game_id and has no match_id: match_id
--                           stays the id of a 1v1 match and nothing else.
--                           Two kinds, told by scope and key together: a
--                           player's day ('sitting', key 'mode ...'), and two
--                           players of one game ('game', key 'pair ...'),
--                           which the api that comes with this file neither
--                           writes nor shows
--   flagged_matches         match_id may be null; team_match_id and
--                           ffa_match_id name the game of a flag of a mode.
--                           Exactly one of the three is set
--
-- No row of any table that stands is changed. What is evaluated, and whether a
-- finding is stored, is decided by the loaded review rules revision. Nothing
-- in this file, nor in the api it comes with, posts a flag for these modes.
--
-- Requires 027, 053, 154, 368, 370 and 390. It makes no table.
--
-- DEPLOY ORDER: THIS FILE FIRST, then the api. An older api never names the
-- new columns: its rows take the defaults ('1v1', null) and pass every check.
--
-- RE-RUNS. Every ALTER and every index stands behind a look at the catalog, so
-- a second run issues none of them and takes no lock on the two live tables
-- (ADD COLUMN IF NOT EXISTS and CREATE INDEX IF NOT EXISTS take theirs before
-- they look). 390 run again after this file puts back a domain check without
-- 'mode' (and is refused while a mode finding stands); this file run once more
-- puts it right, as it looks at what the check says and not at its name alone.
--
-- LOCKS. Taken inside the DO block and held to COMMIT: seat_evidence_findings and
-- flagged_matches ACCESS EXCLUSIVE; team_matches and ffa_matches SHARE ROW
-- EXCLUSIVE (the two foreign keys), under which they can be read but a game
-- report waits. Both columns of the findings table come from the catalog
-- alone (a constant default and a null: no rewrite); each check reads its
-- table once, and both tables are small.
-- THE HOLD. lock_timeout bounds only the wait for a lock (5 s each); the hold
-- up to COMMIT is bounded by statement_timeout plus
-- idle_in_transaction_session_timeout: 25 s + 5 s = 30 s. The COMMIT's own
-- local completion is outside every timeout, and synchronous_commit = local
-- keeps it from waiting for a standby.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $m472$
DECLARE
  fnd   regclass := to_regclass(format('%I.seat_evidence_findings', current_schema()));
  flg   regclass := to_regclass(format('%I.flagged_matches', current_schema()));
  got   text;
BEGIN
  IF fnd IS NULL OR flg IS NULL THEN
    RAISE EXCEPTION '472: seat_evidence_findings or flagged_matches is missing (368 and 027 come first)';
  END IF;

  -- seat_evidence_findings
  IF NOT EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid = fnd AND attname = 'mode'
                    AND NOT attisdropped) THEN
    ALTER TABLE seat_evidence_findings ADD COLUMN mode VARCHAR(8) NOT NULL DEFAULT '1v1';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid = fnd AND attname = 'game_id'
                    AND NOT attisdropped) THEN
    ALTER TABLE seat_evidence_findings ADD COLUMN game_id UUID NULL;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = fnd
                    AND conname = 'seat_evidence_findings_domain'
                    AND position('''mode''' IN pg_get_constraintdef(oid)) > 0) THEN
    ALTER TABLE seat_evidence_findings DROP CONSTRAINT IF EXISTS seat_evidence_findings_domain;
    ALTER TABLE seat_evidence_findings
        ADD CONSTRAINT seat_evidence_findings_domain CHECK (domain IN ('seat', 'card', 'combat', 'mode'));
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = fnd
                    AND conname = 'seat_evidence_findings_mode') THEN
    ALTER TABLE seat_evidence_findings
        ADD CONSTRAINT seat_evidence_findings_mode CHECK (
            (mode = '1v1' AND game_id IS NULL AND domain <> 'mode')
         OR (mode IN ('2v2', 'ffa') AND game_id IS NOT NULL AND match_id IS NULL
             AND domain = 'mode'
             AND ((scope = 'sitting' AND dedup_key LIKE 'mode %') OR (scope = 'game' AND dedup_key LIKE 'pair %'))));
  END IF;

  -- flagged_matches
  IF EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid = flg AND attname = 'match_id' AND attnotnull) THEN
    ALTER TABLE flagged_matches ALTER COLUMN match_id DROP NOT NULL;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid = flg AND attname = 'team_match_id'
                    AND NOT attisdropped) THEN
    ALTER TABLE flagged_matches ADD COLUMN team_match_id UUID NULL;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid = flg AND attname = 'ffa_match_id'
                    AND NOT attisdropped) THEN
    ALTER TABLE flagged_matches ADD COLUMN ffa_match_id UUID NULL;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = flg
                    AND conname = 'flagged_matches_one_game') THEN
    ALTER TABLE flagged_matches
        ADD CONSTRAINT flagged_matches_one_game
            CHECK (num_nonnulls(match_id, team_match_id, ffa_match_id) = 1);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid
                  WHERE i.indrelid = flg AND c.relname = 'ix_flagged_matches_team_match') THEN
    CREATE INDEX ix_flagged_matches_team_match ON flagged_matches (team_match_id)
        WHERE team_match_id IS NOT NULL;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid
                  WHERE i.indrelid = flg AND c.relname = 'ix_flagged_matches_ffa_match') THEN
    CREATE INDEX ix_flagged_matches_ffa_match ON flagged_matches (ffa_match_id)
        WHERE ffa_match_id IS NOT NULL;
  END IF;
  -- The foreign keys last: they are what a game report waits for.
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = flg AND contype = 'f'
                    AND conname = 'flagged_matches_team_match_id_fkey') THEN
    ALTER TABLE flagged_matches ADD CONSTRAINT flagged_matches_team_match_id_fkey
        FOREIGN KEY (team_match_id) REFERENCES team_matches (id) ON DELETE CASCADE;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = flg AND contype = 'f'
                    AND conname = 'flagged_matches_ffa_match_id_fkey') THEN
    ALTER TABLE flagged_matches ADD CONSTRAINT flagged_matches_ffa_match_id_fkey
        FOREIGN KEY (ffa_match_id) REFERENCES ffa_matches (id) ON DELETE CASCADE;
  END IF;

  -- The post-check: the guards above ask only whether a name exists.
  SELECT string_agg(c.relname || '.' || a.attname || ' ' || format_type(a.atttypid, a.atttypmod)
                    || CASE WHEN a.attnotnull THEN ' not null' ELSE '' END, ', '
                    ORDER BY c.relname, a.attname)
    INTO got
    FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
   WHERE NOT a.attisdropped
     AND ((a.attrelid = fnd AND a.attname IN ('mode', 'game_id'))
       OR (a.attrelid = flg AND a.attname IN ('match_id', 'team_match_id', 'ffa_match_id')));
  IF got IS DISTINCT FROM 'flagged_matches.ffa_match_id uuid, flagged_matches.match_id uuid, '
                          'flagged_matches.team_match_id uuid, seat_evidence_findings.game_id uuid, '
                          'seat_evidence_findings.mode character varying(8) not null' THEN
    RAISE EXCEPTION '472: the columns stand as: %', coalesce(got, 'missing');
  END IF;
END $m472$;

COMMIT;
