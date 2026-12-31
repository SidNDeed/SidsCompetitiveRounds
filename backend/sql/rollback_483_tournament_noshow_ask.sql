-- rollback_483_tournament_noshow_ask.sql
--
-- WHAT. Reverses migration 483: drops tournament_noshow_asks (its indexes go
-- with it) and tournaments.noshow_policy (its CHECK goes with it).
--
-- REFUSES while any match is in the status 'noshow_ask'. No older api reads
-- that status: such a match would wait for ever. Before the older api is
-- deployed, set noshow_policy to 'tiebreak' and let the open asks end; an ask
-- ends by itself (48 hours after it opened at the latest, except while it is
-- held for a casual game, which an organizer ends). This file does not put
-- such a match back itself: that would hand it to the old rule, which decides
-- it within 30 seconds, and that is a decision about a result.
--
-- ORDER: the api goes first. Deploy an api that names neither the column nor
-- the table, then apply this file. The api of 483's build is never run on a
-- schema without them.
--
-- What this loses: the answers, the reasons and the delivery state of every
-- ask. The results stay: they are in tournament_matches and
-- tournament_signups.
--
-- FORM: BEGIN, the four SET LOCAL lines of 483, the refusal, IF EXISTS
-- statements, COMMIT. A second run drops nothing.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $$
DECLARE
    v_open INTEGER;
BEGIN
    SELECT count(*) INTO v_open FROM tournament_matches WHERE status = 'noshow_ask';
    IF v_open <> 0 THEN
        RAISE EXCEPTION 'rollback_483: % match(es) still in noshow_ask; nothing dropped', v_open;
    END IF;
END
$$;

DROP TABLE IF EXISTS tournament_noshow_asks;
ALTER TABLE tournaments DROP COLUMN IF EXISTS noshow_policy;

COMMIT;
