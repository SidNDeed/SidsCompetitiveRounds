-- 524_noshow_ask_on.sql
--
-- WHAT. Turns on the question after a tournament match that neither player
-- played, for the ONE tournament without a start time that is running: its
-- tournaments.noshow_policy (migration 483) goes from 'tiebreak' to 'ask'. At
-- a deadline that neither of the two met, the api then asks them for 24 hours
-- who goes on, and the organizers for 24 hours more; before, the tie rule
-- decided at once. Sid's ruling of 19 December 2026.
--
-- DEPLOY ORDER: THE API FIRST, then the bot, then this file. It is no step of a
-- deploy and no release tool runs it: it is applied by hand, once, with the
-- box's own word, `migrate:524_noshow_ask_on.sql`, on the primary, when the
-- api and the bot of the tournament batch run and are good.
--
-- NO ID STANDS HERE, and none is put in: the file finds the tournament itself.
-- IT REFUSES, with an error and nothing written, when
--   * no tournament without a start time is running (also: it still takes
--     signups, or is locked),
--   * the last one is over, also when it ends in the very moment of this file,
--   * more than one is running (the index uniq_tournaments_active_per_kind of
--     migration 089 allows one; this file does not lean on it),
--   * the rule is 'ask' already.
-- So a second run is refused as well and changes nothing. After a call that
-- broke off, a second run tells what the first one did: "already" = it is on.
-- A tournament with a start time is never taken: it does not read this rule.
--
-- ONE END WITHOUT AN ERROR AND WITHOUT A CHANGE: a database that holds no
-- tournament at all, as every database that is built new from these files. On
-- the primary that cannot be.
--
-- WHAT IT PRINTS. One NOTICE with the tournament's id and the rule before and
-- after. No line with "goes from" = nothing was changed.
--
-- FROM WHEN IT COUNTS. The api reads the rule afresh for each match whose
-- deadline has passed, under that match's row. A match that was decided before
-- stays decided. One that is overdue and not decided yet is asked too: what
-- counts is the moment the api looks, not the deadline. The next tournament
-- without a start time takes the rule over from this one.
--
-- WAY BACK: rollback_524_noshow_ask_on.sql.
--
-- LOCKS: the row of the running tournament, FOR NO KEY UPDATE, for a moment;
-- no match and no player. A tournament that is being ended holds that row: the
-- file waits for it, at most 5 s, and then reads the row as it was left. A
-- timeout writes nothing and the file can be applied again.
--
-- FORM: BEGIN, the four SET LOCAL lines of 483, one block, COMMIT.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $$
DECLARE
    v_running UUID[];
    v_last    TEXT;
    v_rule    TEXT;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM tournaments) THEN
        RAISE NOTICE '524: this database holds no tournament at all; nothing written';
        RETURN;
    END IF;

    SELECT array_agg(r.id) INTO v_running
      FROM (SELECT id FROM tournaments
             WHERE kind = 'async' AND status = 'running'
             ORDER BY id
               FOR NO KEY UPDATE) AS r;

    IF v_running IS NULL THEN
        SELECT status INTO v_last FROM tournaments
         WHERE kind = 'async' ORDER BY created_at DESC, id LIMIT 1;
        IF v_last IN ('completed', 'cancelled') THEN
            RAISE EXCEPTION '524: the last tournament without a start time is over (%); nothing written', v_last;
        END IF;
        RAISE EXCEPTION '524: no tournament without a start time is running (%); nothing written',
            coalesce('the last one: ' || v_last, 'there is none');
    END IF;

    IF cardinality(v_running) > 1 THEN
        RAISE EXCEPTION '524: % tournaments without a start time are running, not one; nothing written',
            cardinality(v_running);
    END IF;

    SELECT noshow_policy INTO v_rule FROM tournaments WHERE id = v_running[1];
    IF v_rule = 'ask' THEN
        RAISE EXCEPTION '524: tournament % has the rule ask already; nothing written', v_running[1];
    END IF;

    UPDATE tournaments SET noshow_policy = 'ask' WHERE id = v_running[1];
    RAISE NOTICE '524: tournament % (no start time, running): the rule goes from % to ask', v_running[1], v_rule;
END
$$;

COMMIT;
