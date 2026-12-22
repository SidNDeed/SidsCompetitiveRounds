-- 473_cheat_read_indexes.sql
--
-- WHAT. Four indexes for the reads of the in-game Cheats tab, and no data:
--
--   ix_seat_evidence_games_match      seat_evidence_games (match_id)
--   ix_identity_clock_games_match     identity_clock_games (match_id)
--                                     the lane's game rows of one match (the
--                                     card and combat lanes have theirs from
--                                     370 and 390)
--   ix_seat_evidence_findings_match   seat_evidence_findings (match_id)
--                                     the findings of one match, and of the
--                                     matches of one player
--   ix_seat_evidence_findings_rule    seat_evidence_findings (rule_id)
--                                     the findings of one check or of the
--                                     checks of one cheat, and a sitting
--                                     pass's look at one rule's own findings
--
-- WHY THESE COLUMNS AND NO MORE. The evidence workers write computed_at and
-- processed_at again each time they come back to a row, and rules_rev when
-- another rule set judges it. An index holding a value that changes takes a new
-- entry for that write, so none of the three is in an index here. rule_id never
-- changes; match_id changes when a game's row finds its match, and when the
-- last game of a day's finding moves on.
--
-- Requires 368 and 372. It names nothing that 472 adds.
--
-- DEPLOY ORDER: THIS FILE FIRST, or after the api: no api names an index, and
-- the reads give the same answers without them.
--
-- THE PLAIN FORM, NOT THE CONCURRENT ONE. Only the evidence workers write to
-- these three tables, so a worker waits while the indexes build and no player's
-- request does; the concurrent form cannot run in a transaction, could leave an
-- index half made, and would have none of the bounds below.
--
-- LOCKS. Each CREATE INDEX holds SHARE on its table to COMMIT: reads go on,
-- writes wait. The two games tables come before the findings table because a
-- worker writes a game's row first and its findings second; taken the other way
-- round, this file and a worker could each wait for the other.
-- lock_timeout bounds each wait for a lock at 5 s; the hold up to COMMIT is
-- bounded by statement_timeout plus idle_in_transaction_session_timeout, 25 s +
-- 5 s = 30 s. The COMMIT's own local completion is outside every timeout, and
-- synchronous_commit = local keeps it from waiting for a standby. Past a bound
-- the whole file is undone, and it is applied again.
--
-- RE-RUNS. The file writes its mark on each index it makes (COMMENT ON INDEX).
-- A second run finds the marks, issues no CREATE INDEX and takes no lock that a
-- writer waits for. A relation of one of the four names without the mark stops
-- the file with nothing changed, whatever its columns. models.py does not
-- declare the four: a database built from the models would then hold them
-- unmarked, and this file would refuse it.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $indexes$
DECLARE
  mark  constant text := 'made by the cheat read indexes migration';
  made  text[];
  other text;
BEGIN
  SELECT coalesce(array_agg(x.name) FILTER (WHERE x.said = mark), '{}'),
         string_agg(x.name, ', ' ORDER BY x.name) FILTER (WHERE x.said IS DISTINCT FROM mark)
    INTO made, other
    FROM (SELECT c.relname::text AS name, obj_description(c.oid, 'pg_class') AS said
            FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
           WHERE n.nspname = current_schema()
             AND c.relname IN ('ix_seat_evidence_games_match', 'ix_identity_clock_games_match',
                               'ix_seat_evidence_findings_match', 'ix_seat_evidence_findings_rule')) x;
  IF other IS NOT NULL THEN
    RAISE EXCEPTION 'cheat read indexes: a name this file creates already stands without its mark: %', other;
  END IF;

  IF NOT 'ix_seat_evidence_games_match' = ANY (made) THEN
    CREATE INDEX ix_seat_evidence_games_match ON seat_evidence_games (match_id);
    COMMENT ON INDEX ix_seat_evidence_games_match IS 'made by the cheat read indexes migration';
  END IF;
  IF NOT 'ix_identity_clock_games_match' = ANY (made) THEN
    CREATE INDEX ix_identity_clock_games_match ON identity_clock_games (match_id);
    COMMENT ON INDEX ix_identity_clock_games_match IS 'made by the cheat read indexes migration';
  END IF;
  IF NOT 'ix_seat_evidence_findings_match' = ANY (made) THEN
    CREATE INDEX ix_seat_evidence_findings_match ON seat_evidence_findings (match_id);
    COMMENT ON INDEX ix_seat_evidence_findings_match IS 'made by the cheat read indexes migration';
  END IF;
  IF NOT 'ix_seat_evidence_findings_rule' = ANY (made) THEN
    CREATE INDEX ix_seat_evidence_findings_rule ON seat_evidence_findings (rule_id);
    COMMENT ON INDEX ix_seat_evidence_findings_rule IS 'made by the cheat read indexes migration';
  END IF;
END $indexes$;

COMMIT;
