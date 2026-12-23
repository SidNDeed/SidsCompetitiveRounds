-- rollback_495_player_and_feed_indexes.sql
-- Reverses migration 495: drops its eight indexes. No row and no column is touched.
--
-- ORDER: none. Every api answers the same without them and reads the tables whole again.
--
-- WHAT IT DROPS: the first block looks up each of the eight names as the DROP below it would. A name that stands on something
-- other than 495's index (another table, another schema, other columns or condition, a unique index, or an index that a
-- constraint holds) stops the file there, by name, and nothing is dropped: it is not 495's, so look at it and rename or drop
-- it by hand. An index with 495's definition that is NOT VALID (a build that was stopped) is dropped with the rest: that is
-- this file's use before a second run of 495. A name that is missing is passed over.
--
-- FORM: run it statement by statement and stopping at the first error (psql with ON_ERROR_STOP, -f or on stdin; not
-- --single-transaction). Each index is dropped CONCURRENTLY, outside of a transaction: it waits for the transactions that use
-- its table and holds up no reader and no writer.
-- It is run once, by one operator, in the landing's own hour, with no other index work meanwhile: the look at the names and
-- the drops are separate statements.
-- Stopped half way: run it again whole. A second run changes nothing.

DO $r495$
DECLARE
  other_ text;
BEGIN
  -- The eight as 495's last step asks for them, but for validity.
  SELECT string_agg(w.n, ', ' ORDER BY w.n) INTO other_
    FROM (VALUES
            ('idx_ranked_series_player1_status', 'ranked_series', 'btree (player1_id, status)'),
            ('idx_ranked_series_player2_status', 'ranked_series', 'btree (player2_id, status)'),
            ('idx_ranked_series_completed', 'ranked_series',
             'btree (completed_at) WHERE (status = ''completed''::text)'),
            ('idx_team_series_completed', 'team_series',
             'btree (completed_at) WHERE (status = ''completed''::text)'),
            ('idx_ovt_series_completed', 'ovt_series',
             'btree (completed_at) WHERE (status = ''completed''::text)'),
            ('idx_ffa_matches_ended', 'ffa_matches',
             'btree (ended_at) WHERE (invalidated_at IS NULL)'),
            ('idx_gold_tx_reference', 'gold_transactions',
             'btree (reference_id) WHERE (reference_id IS NOT NULL)'),
            ('idx_spectate_leases_game_all', 'spectate_leases', 'btree (game_id)')
         ) AS w(n, t, d)
   WHERE to_regclass(w.n) IS NOT NULL
     AND NOT EXISTS (
         SELECT 1
           FROM pg_index i
           JOIN pg_class c ON c.oid = i.indexrelid
           JOIN pg_class t ON t.oid = i.indrelid
          WHERE i.indexrelid = to_regclass(w.n)
            AND c.relnamespace = (SELECT oid FROM pg_namespace WHERE nspname = current_schema())
            AND t.relnamespace = c.relnamespace
            AND t.relname = w.t
            AND NOT i.indisunique
            AND NOT EXISTS (SELECT 1 FROM pg_constraint k WHERE k.conindid = i.indexrelid)
            AND replace(substr(pg_get_indexdef(i.indexrelid),
                               strpos(pg_get_indexdef(i.indexrelid), ' USING ') + 7),
                        '(status)::text', 'status') = w.d);
  IF other_ IS NOT NULL THEN
    RAISE EXCEPTION 'rollback_495: nothing is dropped: not the index of migration 495: %', other_
      USING HINT = 'Look at each one named, rename or drop it by hand, then run this file again.';
  END IF;
END
$r495$;

DROP INDEX CONCURRENTLY IF EXISTS idx_spectate_leases_game_all;
DROP INDEX CONCURRENTLY IF EXISTS idx_gold_tx_reference;
DROP INDEX CONCURRENTLY IF EXISTS idx_ffa_matches_ended;
DROP INDEX CONCURRENTLY IF EXISTS idx_ovt_series_completed;
DROP INDEX CONCURRENTLY IF EXISTS idx_team_series_completed;
DROP INDEX CONCURRENTLY IF EXISTS idx_ranked_series_completed;
DROP INDEX CONCURRENTLY IF EXISTS idx_ranked_series_player2_status;
DROP INDEX CONCURRENTLY IF EXISTS idx_ranked_series_player1_status;
