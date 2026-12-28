-- rollback_524_noshow_ask_on.sql
--
-- WHAT. Takes migration 524 back: the tournament without a start time that is
-- not over goes back to the rule 'tiebreak', and so does the last one when it
-- is over, for the next one takes its rule over. Older ones keep what they
-- had: nothing decides by their rule any more. From this file's commit on, a
-- match that neither player played is decided at its deadline by the tie rule.
--
-- WHAT IT LEAVES. A question that is open goes on and ends by its own times,
-- 48 hours after it opened as a rule: the api does not read the rule for it.
-- One that stays longer needs a person: a casual game holds it, a bet on it
-- cannot go back, a decided series was not carried into the bracket, or its
-- tournament does not run any more. The file says how many matches wait with an
-- open question, those of a tournament with a start time among them. It is the
-- count for which rollback_483 refuses. So before an older api is deployed:
-- first this file, then wait until the number is 0 (a second run prints it
-- anew).
--
-- It is no step of a code rollback: an older api does not read the rule.
--
-- WHAT IT PRINTS. One NOTICE: how many tournaments went back and how many
-- questions are open. It ends without an error, except when the wait of 5 s
-- runs out (nothing is written; apply it again) or when 483 was taken back
-- before. A second run changes nothing.
--
-- LOCKS: the row of each tournament that goes back, for a moment.
--
-- FORM: BEGIN, the four SET LOCAL lines of 524, one block, COMMIT.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $$
DECLARE
    v_back INTEGER;
    v_open INTEGER;
BEGIN
    UPDATE tournaments SET noshow_policy = 'tiebreak'
     WHERE kind = 'async' AND noshow_policy = 'ask'
       AND (status IN ('voting', 'locked', 'running')
            OR id = (SELECT id FROM tournaments
                      WHERE kind = 'async' ORDER BY created_at DESC, id LIMIT 1));
    GET DIAGNOSTICS v_back = ROW_COUNT;
    SELECT count(*) INTO v_open FROM tournament_matches WHERE status = 'noshow_ask';
    RAISE NOTICE 'rollback_524: % tournament(s) back to tiebreak, % question(s) open', v_back, v_open;
END
$$;

COMMIT;
