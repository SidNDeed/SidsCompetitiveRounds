-- rollback_442_void_counters_credit_delta.sql
--
-- WHAT. Reverses migration 442: drops title_ladder_credits.delta.
--
-- ORDER: the api goes first. Deploy an api that never names the column, then
-- apply this file. The api of 442's build writes the column with every claim
-- and is never run on a table without it.
--
-- NOT NEEDED TO GO BACK. The column is nullable and the older api runs with
-- it, so taking the api back is enough; this file only tidies.
--
-- WHEN IT REFUSES. A claim of a voided game that carries an amount or a 0 is
-- the only mark that the game was already taken out of the ladder. Without
-- the mark a later 442 and 443 would take the game out a second time. While
-- one such claim stands, the file stops and changes nothing: leave the column.
--
-- What it loses otherwise: the stored amounts of valid games. A later void
-- then works a ladder of games, wins or losses out from the game, as for a
-- claim made before 442. The amount of a gold, card or play-style ladder is
-- gone for good: a later void leaves such a claim counted and says so.
--
-- FORM: BEGIN, SET LOCAL lines, one guard, one IF EXISTS statement, COMMIT.
-- The guard reads the column only while it is there, so a second run drops
-- nothing.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';

DO $vc_marks$
DECLARE n INTEGER;
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns
                WHERE table_schema = current_schema()
                  AND table_name = 'title_ladder_credits' AND column_name = 'delta') THEN
        LOCK TABLE title_ladder_credits IN ACCESS EXCLUSIVE MODE;
        SELECT COUNT(*) INTO n
          FROM title_ladder_credits c
         WHERE c.delta IS NOT NULL
           AND split_part(c.reference_id, '#', 1) IN (
                SELECT m.id::TEXT FROM matches m WHERE m.invalidated_at IS NOT NULL
                UNION ALL
                SELECT tm.id::TEXT FROM team_matches tm WHERE tm.invalidated_at IS NOT NULL);
        IF n > 0 THEN
            RAISE EXCEPTION 'rollback 442: % claim(s) of voided games carry their mark; leave the column', n;
        END IF;
    END IF;
END
$vc_marks$;

ALTER TABLE title_ladder_credits DROP COLUMN IF EXISTS delta;

COMMIT;
