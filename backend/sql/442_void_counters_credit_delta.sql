-- 442: VOID-COUNTERS-1, HALF 1, schema.
--
-- title_ladder_credits.delta: what one claim added to its count ladder, so that
-- a later void of the game takes back exactly that much (title_ladders
-- .void_recount_ladders). Nullable with no default: a catalogue-only change,
-- no rewrite of the table. The hook (record_completed_games) works the amount
-- out before the claim and inserts it with the row.
--   NULL: claimed before this column, or an Apex claim (a run, not a count).
--   0:    counts nothing, or already taken back by a void.
--
-- DEPLOY ORDER: THIS FILE FIRST, THE API SECOND.
-- The new api names the column in the hook's INSERT and in the void's recount,
-- so without it a finished game's ladder claim fails. The api before it never
-- names the column and runs on the migrated table unchanged.
-- Back: rollback_442_void_counters_credit_delta.sql (the api first).
-- Explicit BEGIN and COMMIT: SET LOCAL lives only inside a transaction, and
-- psql -f wraps nothing (lesson 340).

BEGIN;

SET LOCAL lock_timeout = '5s';

ALTER TABLE title_ladder_credits ADD COLUMN IF NOT EXISTS delta INTEGER;

COMMENT ON COLUMN title_ladder_credits.delta IS
    'What this claim added to its count ladder (VOID-COUNTERS-1). NULL: claimed before this column, or an Apex claim; 0: counts nothing or already taken back by a void.';

COMMIT;
