-- 495: eight indexes for reads that had none. No column, no row and no present index is changed.
--
--   idx_ranked_series_player1_status    ranked_series, one player's series (the streak, the player's page), seat 1
--   idx_ranked_series_player2_status    the same, seat 2
--   idx_ranked_series_completed         the recent 1v1 series, by the time they ended
--   idx_team_series_completed           the recent 2v2 series
--   idx_ovt_series_completed            the recent 1v2 series
--   idx_ffa_matches_ended               the recent FFA games: idx_ffa_matches_created is on another column
--   idx_gold_tx_reference               the ledger's rows of one game, series or item (reference_id)
--   idx_spectate_leases_game_all        every lease of a game: idx_spectate_leases_game leaves out the leases that ended
--
-- NOT HERE: player_items (item_id). It stands in migration 497 as idx_player_items_item.
--
-- No code names these indexes, and no answer depends on them. models.py does not declare them.
--
-- DEPLOY ORDER: THIS FILE FIRST; the api before it and the api after it both run with and without it.
-- Rollback: rollback_495_player_and_feed_indexes.sql, at any time.
--
-- FORM: run it statement by statement (psql -f, or psql reading it on stdin; not --single-transaction). Each index is
-- built CONCURRENTLY, in a statement of its own outside of a transaction: the table is written on while it builds. A build
-- waits for the transactions that were open when it began, so do not run this file while a dump is being taken.
-- The one transaction at the end reads the catalog and changes nothing. It asks for EACH of the eight that it stands on the
-- right table with the right columns and condition, and that it is valid.
-- STOPPED HALF WAY: the indexes built so far stay and do no harm. A build that was stopped leaves an index that is not valid,
-- and IF NOT EXISTS passes over it, as it passes over an index of that name with another definition. The last step refuses
-- both and names them. NOT VALID: the way out is the rollback file, then this file again. DEFINED OTHERWISE: that index is not
-- this file's, and the rollback file refuses it too and drops nothing; look at it, rename or drop it by hand, then run this
-- file again. A second run of a finished file changes nothing.

CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_ranked_series_player1_status
    ON ranked_series (player1_id, status);

CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_ranked_series_player2_status
    ON ranked_series (player2_id, status);

CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_ranked_series_completed
    ON ranked_series (completed_at)
    WHERE status = 'completed';

CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_team_series_completed
    ON team_series (completed_at)
    WHERE status = 'completed';

CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_ovt_series_completed
    ON ovt_series (completed_at)
    WHERE status = 'completed';

CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_ffa_matches_ended
    ON ffa_matches (ended_at)
    WHERE invalidated_at IS NULL;

CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_gold_tx_reference
    ON gold_transactions (reference_id)
    WHERE reference_id IS NOT NULL;

CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_spectate_leases_game_all
    ON spectate_leases (game_id);

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL idle_in_transaction_session_timeout = '5s';
SET LOCAL statement_timeout = '25s';
SET LOCAL synchronous_commit = local;

DO $m495$
DECLARE
  wrong_ text;
BEGIN
  -- pg_get_indexdef writes a varchar column in a condition as (status)::text; both spellings are read as status.
  SELECT string_agg(w.n, ', ' ORDER BY w.n) INTO wrong_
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
   WHERE NOT EXISTS (
         SELECT 1
           FROM pg_index i
           JOIN pg_class c ON c.oid = i.indexrelid
           JOIN pg_class t ON t.oid = i.indrelid
          WHERE c.relnamespace = (SELECT oid FROM pg_namespace WHERE nspname = current_schema())
            AND t.relnamespace = c.relnamespace
            AND c.relname = w.n
            AND t.relname = w.t
            AND NOT i.indisunique
            AND i.indisvalid
            AND replace(substr(pg_get_indexdef(i.indexrelid),
                               strpos(pg_get_indexdef(i.indexrelid), ' USING ') + 7),
                        '(status)::text', 'status') = w.d);
  IF wrong_ IS NOT NULL THEN
    RAISE EXCEPTION '495: post-check FAILED: missing, not valid or defined otherwise: %', wrong_
      USING HINT = 'Missing: run this file again. Not valid: run rollback_495_player_and_feed_indexes.sql, '
                   'then this file again. Defined otherwise: that rollback refuses it too; look at it, '
                   'rename or drop it by hand, then run this file again.';
  END IF;
  RAISE NOTICE '495: post-check OK: eight indexes ready';
END
$m495$;

COMMIT;
