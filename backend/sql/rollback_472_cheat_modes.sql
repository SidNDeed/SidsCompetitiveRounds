-- rollback_472_cheat_modes.sql
--
-- Removes what 472_cheat_modes.sql added: its two tables, its cursor row, the
-- columns, checks, keys and indexes it gave seat_evidence_findings and
-- flagged_matches, and puts back the domain check of 390 and the NOT NULL of
-- flagged_matches.match_id.
--
-- DEPLOY ORDER: THE API FIRST. Deploy an api that never names mode, game_id or
-- the two tables, then run this file.
--
-- WHAT IT LOSES. Every stored finding of a mode: the counters they were
-- computed from stay, and the pass finds them again. A FLAG of a mode is a
-- moderation record, and this file deletes none: while one stands it stops
-- with nothing changed. The build that comes with 472 writes none.
--
-- FORM: BEGIN, the four SET LOCAL lines of 472, one DO block, COMMIT; the hold
-- is bounded as there (30 s before COMMIT). A second run finds nothing to
-- remove and takes no lock on the two live tables. A table an earlier rollback
-- already dropped is passed over.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $r472$
DECLARE
  fnd regclass := to_regclass(format('%I.seat_evidence_findings', current_schema()));
  flg regclass := to_regclass(format('%I.flagged_matches', current_schema()));
  cur regclass := to_regclass(format('%I.review_cursor', current_schema()));
  n   bigint;
BEGIN
  IF EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid = fnd AND attname = 'mode' AND NOT attisdropped) THEN
    DELETE FROM seat_evidence_findings WHERE mode <> '1v1';
    ALTER TABLE seat_evidence_findings DROP CONSTRAINT IF EXISTS seat_evidence_findings_mode;
    ALTER TABLE seat_evidence_findings DROP COLUMN mode;
    ALTER TABLE seat_evidence_findings DROP COLUMN IF EXISTS game_id;
  END IF;
  IF EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = fnd
                AND conname = 'seat_evidence_findings_domain'
                AND position('''mode''' IN pg_get_constraintdef(oid)) > 0) THEN
    ALTER TABLE seat_evidence_findings DROP CONSTRAINT seat_evidence_findings_domain;
    ALTER TABLE seat_evidence_findings
        ADD CONSTRAINT seat_evidence_findings_domain CHECK (domain IN ('seat', 'card', 'combat'));
  END IF;

  IF EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid = flg AND attname = 'team_match_id'
                AND NOT attisdropped) THEN
    LOCK TABLE flagged_matches IN ACCESS EXCLUSIVE MODE;
    SELECT count(*) INTO n FROM flagged_matches WHERE match_id IS NULL;
    IF n > 0 THEN
      RAISE EXCEPTION 'rollback 472: % flag(s) name a game of a mode; nothing is changed', n;
    END IF;
    ALTER TABLE flagged_matches DROP CONSTRAINT IF EXISTS flagged_matches_one_game;
    ALTER TABLE flagged_matches DROP COLUMN team_match_id;
    ALTER TABLE flagged_matches DROP COLUMN IF EXISTS ffa_match_id;
    ALTER TABLE flagged_matches ALTER COLUMN match_id SET NOT NULL;
  END IF;

  IF cur IS NOT NULL THEN
    DELETE FROM review_cursor WHERE name = 'mode_sittings';
  END IF;
  DROP TABLE IF EXISTS review_mode_dirty;
  DROP TABLE IF EXISTS review_mode_seen;
END $r472$;

COMMIT;
