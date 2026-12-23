-- rollback_473_cheat_read_indexes.sql
--
-- Removes the four indexes that 473_cheat_read_indexes.sql made, by name. No
-- row, column or other index is touched, and no api names them: the reads of the
-- Cheats tab give the same answers and take longer. IF EXISTS, so a second run
-- does nothing and takes no lock on the tables.
--
-- DEPLOY ORDER: THIS FILE FIRST, or after the api; neither side needs the other.
--
-- LOCKS. DROP INDEX holds ACCESS EXCLUSIVE on each index's table to COMMIT, so
-- reads of the three tables wait as well, for the length of the drop. The games
-- tables come first, as in the migration. A read of the tab holds several of
-- these tables at once, so the two can meet the wrong way round; the server then
-- ends one of them, and that one is run again. The bounds are the migration's:
-- 5 s for each wait, 30 s for the hold before COMMIT.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DROP INDEX IF EXISTS ix_seat_evidence_games_match, ix_identity_clock_games_match,
                     ix_seat_evidence_findings_match, ix_seat_evidence_findings_rule;

COMMIT;
