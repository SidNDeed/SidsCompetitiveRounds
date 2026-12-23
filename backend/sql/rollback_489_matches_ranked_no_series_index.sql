-- rollback_489_matches_ranked_no_series_index.sql
--
-- Removes what 489_matches_ranked_no_series_index.sql added: the partial index
-- idx_matches_ranked_no_series on `matches`, also when a stopped build left it
-- not valid. No row, no column and no other index is touched. Nothing reads
-- the index by name.
--
-- DEPLOY ORDER: EITHER ORDER WITH THE API; prefer the api first. An api that
-- still asks 489's question answers the same without the index and reads
-- `matches` whole for it, once for each statement.
--
-- CONCURRENTLY, so reads of `matches` and game reports continue; it must stand
-- outside a transaction block, so this file has none. IF EXISTS: a second run
-- does nothing.

DROP INDEX CONCURRENTLY IF EXISTS idx_matches_ranked_no_series;
