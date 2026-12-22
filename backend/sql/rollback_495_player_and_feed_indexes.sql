-- rollback_495_player_and_feed_indexes.sql
-- Reverses migration 495: drops its eight indexes. No row and no column is touched.
--
-- ORDER: none. Every api answers the same without them and reads the tables whole again.
--
-- FORM: run it statement by statement (psql -f, or psql reading it on stdin; not --single-transaction). Each index is
-- dropped CONCURRENTLY, outside of a transaction: it waits for the transactions that use its table and holds up no
-- reader and no writer. It drops by NAME, so also an index of one of these names that is not valid or is defined otherwise:
-- that is its use before a second run of 495.
-- Stopped half way: run it again whole. Every step is IF EXISTS and a second run changes nothing.

DROP INDEX CONCURRENTLY IF EXISTS idx_spectate_leases_game_all;
DROP INDEX CONCURRENTLY IF EXISTS idx_gold_tx_reference;
DROP INDEX CONCURRENTLY IF EXISTS idx_ffa_matches_ended;
DROP INDEX CONCURRENTLY IF EXISTS idx_ovt_series_completed;
DROP INDEX CONCURRENTLY IF EXISTS idx_team_series_completed;
DROP INDEX CONCURRENTLY IF EXISTS idx_ranked_series_completed;
DROP INDEX CONCURRENTLY IF EXISTS idx_ranked_series_player2_status;
DROP INDEX CONCURRENTLY IF EXISTS idx_ranked_series_player1_status;
