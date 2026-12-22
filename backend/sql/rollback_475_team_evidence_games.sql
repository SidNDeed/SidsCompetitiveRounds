-- rollback_475_team_evidence_games.sql
--
-- Removes what 475_team_evidence_games.sql added, and the findings that were
-- made pair by pair (domain 'mode', scope 'game').
--
-- DEPLOY ORDER: THE API FIRST. Deploy an api without the pass, then run this
-- file. Before rollback_472, which removes the columns this file reads.
--
-- WHAT IT LOSES. The imported rule_pair rows, which game each record was tied
-- to, the counts of missing records, and the pair findings. The records stay,
-- untied: an api with the pass ties again those of the last 14 days and then
-- deletes the older ones. A game whose lists were removed by retention cannot
-- be judged again.
--
-- LOCKS and FORM as 475: team_evidence ACCESS EXCLUSIVE to COMMIT, bounded by
-- 25 s + 5 s = 30 s before COMMIT. A second run finds nothing to remove.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $r475$
DECLARE
  ev  regclass := to_regclass(format('%I.team_evidence', current_schema()));
  fnd regclass := to_regclass(format('%I.seat_evidence_findings', current_schema()));
BEGIN
  IF EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid = fnd AND attname = 'game_id' AND NOT attisdropped) THEN
    DELETE FROM seat_evidence_findings WHERE domain = 'mode' AND scope = 'game' AND flag_id IS NULL;
  END IF;
  IF EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid = ev AND attname = 'lists_purged_at'
                AND NOT attisdropped) THEN
    DROP INDEX IF EXISTS ix_team_evidence_unattached, ix_team_evidence_match, ix_team_evidence_room;
    ALTER TABLE team_evidence DROP COLUMN lists_purged_at;
    UPDATE team_evidence SET match_table = NULL, match_id = NULL, attached_at = NULL
     WHERE match_id IS NOT NULL;
    UPDATE team_evidence_others SET attached = NULL WHERE attached IS NOT NULL;
  END IF;
  DROP TABLE IF EXISTS team_evidence_games, rule_pair;
END $r475$;

COMMIT;
