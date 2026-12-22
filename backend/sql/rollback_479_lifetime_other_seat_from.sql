-- rollback_479_lifetime_other_seat_from.sql
--
-- WHAT. Nothing is removed, on purpose. 479 wrote one row that no code reads:
-- the moment before which no api had counted the other seat of a 1v1 game. That
-- stays true whatever api runs later. Were the row removed, a later run of 479
-- would write a LATER moment, and the refill would take games the api had
-- already counted: those games would stand twice in a player's totals.
--
-- ORDER: roll back the api alone. The earlier api runs unchanged beside the row
-- and counts the reporter's seat only, as before.
--
-- What an api rollback does not undo: totals added for the other seat stay.
-- They are games that were played.
--
-- FORM: BEGIN, the four SET LOCAL lines, one check that reads, COMMIT.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $r479$
BEGIN
  IF to_regclass('stats_epoch_resets') IS NOT NULL
     AND EXISTS (SELECT 1 FROM stats_epoch_resets WHERE epoch_key = 'lifetime_other_seat_from') THEN
    RAISE NOTICE 'rollback 479: the row lifetime_other_seat_from stays (see the head of this file)';
  END IF;
END $r479$;

COMMIT;
