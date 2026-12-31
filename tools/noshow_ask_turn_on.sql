-- noshow_ask_turn_on.sql: a data statement, not a migration. It gives ONE
-- tournament, named by its id, the rule 'ask' for a match that neither player
-- played (tournaments.noshow_policy, migration 483).
--
-- MIGRATION 524 DOES THIS WORK NOW: backend/sql/524_noshow_ask_on.sql finds the
-- running tournament without a start time by itself and gives it the same rule.
-- This file takes the tournament whose id is put into it, running or not yet
-- begun; backend/tests/test_tournament_noshow_ask_pg.py applies it.
--
-- WHAT IT NEEDS: the column of migration 483. The api that has
-- tournament_noshow.py reads the rule, and the bot asks the two players.
--
-- A TOURNAMENT WITH A START TIME (kind 'sync') is refused: its short ask does
-- not read this rule, and nothing else of it does.
--
-- It refuses unless the tournament exists, is not over ('voting', 'locked' or
-- 'running') and stands at 'tiebreak'. A refusal changes nothing. In a running
-- tournament the rule counts for every deadline that is looked at after it: the
-- api reads it afresh for each match, under that match's row. A match that was
-- decided before stays as it was decided. The next async tournament copies the
-- rule from the last one; a tournament with a start time always begins at
-- 'tiebreak'.
--
-- LOCK: the tournament's row, until COMMIT.
--
-- Put the tournament's id in v_tournament.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '25s';

DO $$
DECLARE
    v_tournament UUID := '00000000-0000-0000-0000-000000000000';
    v_kind   TEXT;
    v_status TEXT;
    v_policy TEXT;
BEGIN
    SELECT kind, status, noshow_policy INTO v_kind, v_status, v_policy
      FROM tournaments WHERE id = v_tournament FOR NO KEY UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'noshow_ask_turn_on: no such tournament';
    END IF;
    IF v_kind IS DISTINCT FROM 'async' THEN
        RAISE EXCEPTION 'noshow_ask_turn_on: kind % does not read this rule', v_kind;
    END IF;
    IF v_status NOT IN ('voting', 'locked', 'running') THEN
        RAISE EXCEPTION 'noshow_ask_turn_on: status %, the tournament is over', v_status;
    END IF;
    IF v_policy IS DISTINCT FROM 'tiebreak' THEN
        RAISE EXCEPTION 'noshow_ask_turn_on: the rule is % already', v_policy;
    END IF;
    UPDATE tournaments SET noshow_policy = 'ask' WHERE id = v_tournament;
END
$$;

COMMIT;
